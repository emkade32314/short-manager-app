"""Downloader w tle: jeden wątek obok kolejki filmów, żeby pobieranie nie czekało na render rolek."""
import shutil
import time
import traceback

from . import delivery, fetch, links, media, youtube
from .worker import Worker

ATTEMPTS = 3
ACTIVE = ("downloading", "converting")
FOR_THE_USER = {
    youtube.VideoUnavailable: "Sprawdź, czy film otwiera się w przeglądarce bez logowania.",
    youtube.NotEnoughSpace: "Zwolnij miejsce na dysku i kliknij „Spróbuj ponownie”.",
    links.BadLink: "Skopiuj link jeszcze raz.",
}
TEMPORARY = (youtube.DownloadFailed, media.MediaError, fetch.BadFile)


class Downloader(Worker):
    def __init__(self, places, settings, store, online=lambda: True, clock=time.time, tell=None):
        super().__init__("Downloader", tell=tell)
        self.places, self.settings, self.store, self._online, self._clock = places, settings, store, online, clock
        self._titles = {}

    # --- to, co wywołuje ekran -----------------------------------------------------------------------------------

    def look(self, text):
        """Co to za film i co można z niego wybrać."""
        url = links.recognise(text)[1]
        found = links.inspect(url)
        self._titles[url] = found.title
        each = [links.variants(found.platform, film) for film in found.films]
        qualities = []
        for lines in sorted({v.lines for variants in each for v in variants}, reverse=True):
            chosen = [links.pick(variants, lines) for variants in each]
            sizes = [v.size for v in chosen]
            qualities.append({"lines": lines, "smooth": any(v.fps > 31 for v in chosen), "size": sum(sizes) if all(sizes) else 0,
                              "converts": any(v.converts for v in chosen), "minutes": sum(v.minutes for v in chosen)})
        return {"url": url, "platform": found.platform, "title": found.title, "author": found.author, "duration": found.duration, "count": len(found.films),
                "thumbnail": links.thumbnail(found.thumbnail), "qualities": qualities, "sound": any(links.sound(found.platform, film) for film in found.films)}

    def add(self, text, kind, lines):
        platform, url = links.recognise(text)
        if kind not in fetch.KINDS:
            raise links.BadLink("Wybierz typ pliku z listy.")
        job = self.store.add_download(url, platform, self._titles.get(url, ""), kind, lines)
        self.wake()
        return job

    def retry(self, job_id):
        job = self.store.download(job_id)
        if job and job["status"] in ("error", "waiting"):
            self.store.update_download(job_id, status="queued", message="", progress=0, attempts=0, retry_at=None)
            self.wake()

    def remove(self, job_id):
        """Usuwa z listy, a trwające pobieranie przerywa. Pliki, które są już w folderze, zostają."""
        self._forget(job_id, self.store.remove_download)

    # --- praca w tle ---------------------------------------------------------------------------------------------

    def recover(self):
        for job in self.store.downloads():
            if job["status"] in ACTIVE:
                self.store.update_download(job["id"], status="queued", progress=0)

    def tick(self):
        if not self.places.work_disk_ready():
            return False
        self.places.ensure()
        return super().tick()

    def _next(self):
        now = self._clock()
        return next((j for j in self.store.downloads() if j["status"] not in ("done", "error") and (j["retry_at"] or 0) <= now), None)

    def _workspace(self, job_id):
        return self.places.tmp / f"pobieranie-{job_id}"

    def _clean(self, job_id):
        shutil.rmtree(self._workspace(job_id), ignore_errors=True)

    def _advance(self, job):
        folder = self._workspace(job["id"])
        folder.mkdir(parents=True, exist_ok=True)
        files = self._deliver_ready(job, job["files"] or [])
        if len(files) != job["count"]:
            self._fetch_rest(job, folder, files)
        self._clean(job["id"])
        self.store.update_download(job["id"], status="done", progress=1, message="", retry_at=None)
        self.tell(job, "Plik pobrany", self._name(job))

    def _fetch_rest(self, job, folder, files):
        self.store.update_download(job["id"], status="downloading", progress=0, message="", retry_at=None)
        found = links.inspect(job["url"])
        self._still_wanted(job["id"])
        job = {**job, "title": found.title, "count": len(found.films)}
        self.store.update_download(job["id"], title=job["title"], count=job["count"])
        for index in range(len(files), job["count"]):
            self.store.update_download(job["id"], status="downloading", progress=0)
            report = self._reporter(job["id"], lambda done: self.store.update_download(job["id"], progress=done))
            out = fetch.fetch(found.platform, found.films[index], job["kind"], job["lines"], folder, report,
                              lambda stage: self.store.update_download(job["id"], status=stage, progress=0))
            self._still_wanted(job["id"])
            out.rename(folder / f"plik-{index}{out.suffix}")
            files = self._deliver_ready(job, files)
            self.store.update_download(job["id"], attempts=0)

    def _deliver_ready(self, job, files):
        """Przenosi do folderu to, co jest już gotowe. Gdy folder zniknął, plik czeka i nie pobiera się drugi raz."""
        target = self.settings.get("downloads_folder") or self.places.downloads
        for ready in sorted(self._workspace(job["id"]).glob("plik-*")):
            title = f"{job['title']} {len(files) + 1}" if job["count"] > 1 else job["title"]
            files = [*files, str(delivery.deliver(ready, target, title))]
            self.store.update_download(job["id"], files=files)
        return files

    # --- gdy coś pójdzie nie tak ---------------------------------------------------------------------------------

    def _wait(self, job, seconds, message, **fields):
        self.store.update_download(job["id"], status="waiting", message=message, retry_at=self._clock() + seconds, **fields)

    def _failed(self, job, error):
        attempts = self.store.download(job["id"])["attempts"] + 1
        if not self.places.work_disk_ready():
            self._wait(job, 0, f"Podłącz dysk {self.places.disk_name}. Pobieranie ruszy samo.")
        elif isinstance(error, delivery.FolderUnavailable):
            self._wait(job, 60, "Folder na pobrane pliki jest niedostępny. Plik trafi tam sam, gdy folder wróci.")
        elif todo := next((todo for kind, todo in FOR_THE_USER.items() if isinstance(error, kind)), None):
            self._give_up(job, str(error), todo)
        elif isinstance(error, TEMPORARY) and not self._online():
            self._wait(job, 60, "Brak internetu. Pobieranie ruszy samo.")
        elif isinstance(error, TEMPORARY):
            message = "Nie udało się zapisać pliku w wybranym typie." if isinstance(error, media.MediaError) else str(error)
            if attempts < ATTEMPTS:
                self._wait(job, 30 * 4 ** (attempts - 1), f"{message} Spróbuję jeszcze raz.", attempts=attempts)
            else:
                self._give_up(job, message, "Kliknij „Spróbuj ponownie” za jakiś czas.")
        else:
            self._give_up(job, "Nieoczekiwany błąd. Szczegóły są w dzienniku.", "Kliknij „Spróbuj ponownie”.")

    def _name(self, job):
        return (self.store.download(job["id"]) or job)["title"] or job["url"]

    def _give_up(self, job, message, todo):
        self.store.update_download(job["id"], status="error", message=message)
        self.store.log("Downloader", f"Nie udało się pobrać: {self._name(job)}.", why=message, todo=todo, details=traceback.format_exc())
        self.tell(job, "Plik się nie pobrał", f"{self._name(job)}: {message}")
