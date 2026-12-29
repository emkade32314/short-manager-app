"""Kolejka: prowadzi filmy od linku do gotowych rolek.

Jeden wątek robi jeden krok naraz. Wynik każdego kroku od razu trafia do bazy, a następny krok wynika z tego, co w niej
jest. Dlatego po restarcie albo odłączeniu dysku praca idzie dalej od ostatniego skończonego kroku.
"""
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import faces, gemini, media, moments, render, titles, youtube

ATTEMPTS = 3
FOLDER_EVERY = 60  # co ile sekund sprawdzać, czy folder na rolki wrócił
NO_PATEC = "Nie ma pewnego ujęcia Pateca na początek."
ACTIVE = ("downloading", "analyzing", "faces", "rendering")

# Błędy, których ponowienie nie naprawi, i co ma z nimi zrobić człowiek.
FOR_THE_USER = {
    youtube.VideoUnavailable: "Sprawdź, czy film jest publiczny, i dodaj go jeszcze raz.",
    youtube.NotEnoughSpace: "Zwolnij miejsce na dysku z filmami i kliknij „Spróbuj ponownie”.",
    gemini.GeminiKeyError: "Sprawdź klucz Gemini w Ustawieniach.",
    faces.NoPhotos: "Dodaj zdjęcia Pateca w Ustawieniach.",
}


def pieces_length(short):
    """Ile sekund potrwa rolka, razem ze wstawką na początku."""
    return round(sum(length for _, length in render.pieces(short["opening"] or {**short, "hook": None})))


class Missing(Exception):
    """Na Macu brakuje czegoś, bez czego szablon nie wyjdzie taki, jaki ma być."""


class Pipeline:
    def __init__(self, places, settings, store, steps, clock=time.time):
        self.places, self.settings, self.store, self.steps, self._clock = places, settings, store, steps, clock
        self._lock = threading.RLock()
        self._wake, self._stopping = threading.Event(), threading.Event()
        self._thread = None
        self._current, self._removed = None, set()
        self._next_delivery = 0

    # --- to, co wywołuje ekran -----------------------------------------------------------------------------------

    def add(self, text):
        """Dodaje wszystkie linki z wklejonego tekstu."""
        result = {"added": [], "existing": [], "bad": []}
        for word in text.split():
            video = youtube.video_id(word)
            if not video:
                result["bad"].append(word)
                continue
            _, created = self.store.add_film(video, f"https://www.youtube.com/watch?v={video}")
            result["added" if created else "existing"].append(video)
        self.wake()
        return result

    def retry(self, film_id):
        """Jeszcze raz to, co się nie udało: film albo jego błędne i odrzucone rolki."""
        film = self.store.film(film_id)
        if not film or film["status"] in ACTIVE:
            return
        shorts = self.store.shorts(film_id)
        for short in shorts:
            if short["status"] in ("error", "rejected"):
                self.store.update_short(short["id"], status="queued", message="", progress=0)
        fields = {"moments": None} if (film["moments"] or {}).get("done") and not shorts else {}
        self.store.update_film(film_id, status="queued", message="", attempts=0, retry_at=None, progress=0, **fields)
        self.wake()

    def retitle(self, short_id, title):
        """Nowy tytuł: renderuje się tylko ta rolka, a poprzedni plik znika dopiero po udanym nowym."""
        title = titles.censor(" ".join(title.upper().split()))
        if not title:
            raise ValueError("Wpisz tytuł.")
        if len(title) > moments.MAX_TITLE:
            raise ValueError(f"Tytuł może mieć najwyżej {moments.MAX_TITLE} znaków.")
        short = self.store.short(short_id)
        if not short:
            raise ValueError("Tej rolki już nie ma na liście.")
        if short["status"] == "rendering":
            raise ValueError("Ta rolka właśnie się renderuje. Zmień tytuł za chwilę.")
        if title == short["title"]:
            return
        if short["status"] == "rejected":
            self.store.update_short(short_id, title=title)
            return
        self.store.update_short(short_id, title=title, status="queued", message="", progress=0)
        if self.store.film(short["film_id"])["status"] == "done":
            self.store.update_film(short["film_id"], status="queued", message="", attempts=0, retry_at=None)
        self.wake()

    def remove(self, film_id):
        """Usuwa film z listy razem z pobranym plikiem. Rolki zapisane w folderze zostają."""
        with self._lock:
            self.store.remove_film(film_id)
            if self._current == film_id:
                self._removed.add(film_id)  # sprzątnie wątek, który przy nim pracuje
            else:
                self._clean(film_id)

    def wake(self):
        """Coś się zmieniło, więc kolejka ma sprawdzić od razu."""
        self._next_delivery = 0
        self._wake.set()

    # --- praca w tle ---------------------------------------------------------------------------------------------

    def start(self):
        self._stopping.clear()
        self.recover()
        self._thread = threading.Thread(target=self._loop, name="kolejka", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopping.set()
        self._wake.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)  # odpowiedź Gemini może iść minutami, a po restarcie krok i tak rusza od nowa

    def recover(self):
        """Po przerwanej pracy: to, co było w trakcie, wraca do kolejki."""
        for film in self.store.films():
            if film["status"] in ACTIVE:
                self.store.update_film(film["id"], status="queued", progress=0)
            for short in self.store.shorts(film["id"]):
                if short["status"] == "rendering":
                    self.store.update_short(short["id"], status="queued", progress=0)

    def _loop(self):
        while not self._stopping.is_set():
            try:
                busy = self.tick()
            except Exception:
                self.store.log("Kolejka", "Nieoczekiwany błąd kolejki.", todo="Uruchom program ponownie.", details=traceback.format_exc())
                busy = False
            if not busy:
                self._wake.wait(2)
                self._wake.clear()

    def tick(self):
        """Jeden krok pracy. False, gdy nie ma teraz nic do zrobienia."""
        if not self.places.work_disk_ready():
            return False
        self.places.ensure()
        if self._deliver_waiting():
            return True
        with self._lock:
            now = self._clock()
            film = next((f for f in self.store.films() if f["status"] not in ("done", "error") and (f["retry_at"] or 0) <= now), None)
            if not film:
                return False
            self._current = film["id"]
        try:
            self._advance(film)
        except media.Cancelled:
            pass
        except Exception as error:
            self._failed(film, error)
        finally:
            with self._lock:
                self._current = None
                if film["id"] in self._removed:
                    self._removed.discard(film["id"])
                    self._clean(film["id"])
        return True

    def _advance(self, film):
        analysed = (film["moments"] or {}).get("done")
        queued = [s for s in self.store.shorts(film["id"]) if s["status"] == "queued"]
        if analysed and not queued:
            message = "" if self.store.shorts(film["id"]) else "Gemini nie znalazło w tym filmie mocnych momentów."
            self.store.update_film(film["id"], status="done", progress=1, message=message, retry_at=None)
        elif not film["file"] or not Path(film["file"]).exists():
            self._download(film)
        elif not analysed:
            self._find_moments(film)
        elif unopened := [s for s in queued if not s["opening"]]:
            self._find_openings(film, unopened)
        else:
            self._render(film, queued[0])

    def _begin(self, film, status):
        self.store.update_film(film["id"], status=status, progress=0, message="", retry_at=None)
        return self._reporter(film["id"], lambda done: self.store.update_film(film["id"], progress=done))

    def _reporter(self, film_id, save):
        last = [-1.0]

        def report(done):
            self._still_wanted(film_id)
            if done - last[0] >= 0.01:
                last[0] = done
                save(done)
        return report

    def _still_wanted(self, film_id):
        if self._stopping.is_set() or film_id in self._removed:
            raise media.Cancelled

    # --- kroki ---------------------------------------------------------------------------------------------------

    def _download(self, film):
        report = self._begin(film, "downloading")
        result = self.steps.download(film, report, lambda **facts: self.store.update_film(film["id"], **facts))
        self._still_wanted(film["id"])
        self.store.update_film(film["id"], file=result["file"], title=result["title"], duration=result["duration"], attempts=0)

    def _find_moments(self, film):
        report = self._begin(film, "analyzing")
        known = dict((film["moments"] or {}).get("windows", {}))

        def save(answer):
            known.update(answer)
            self.store.update_film(film["id"], moments={"windows": known, "done": False})
        chosen = self.steps.moments(film, report, known, save)
        self._still_wanted(film["id"])
        shorts = []
        for number, moment in enumerate(chosen, 1):
            parts = moments.to_shorts(moment)
            shorts += [{**part, "pair": number if len(parts) > 1 else 0} for part in parts]
        self.store.add_shorts(film["id"], shorts)
        self.store.update_film(film["id"], moments={"windows": known, "done": True}, attempts=0)

    def _find_openings(self, film, shorts):
        report = self._begin(film, "faces")
        found = self.steps.openings(film, shorts, report)
        self._still_wanted(film["id"])
        broken_pairs = {s["pair"] for s, opening in zip(shorts, found) if s["pair"] and not opening}
        for short, opening in zip(shorts, found):
            if opening and short["pair"] not in broken_pairs:
                self.store.update_short(short["id"], opening=opening)
            else:
                reason = "Druga część tej historii nie ma pewnego ujęcia Pateca na początek." if opening else NO_PATEC
                self.store.update_short(short["id"], status="rejected", message=reason)
        self.store.update_film(film["id"], attempts=0)

    def _render(self, film, short):
        if lacking := self.steps.missing():
            raise Missing(f"Brakuje: {', '.join(lacking)}.")
        self.store.update_film(film["id"], status="rendering", message="", retry_at=None)
        self.store.update_short(short["id"], status="rendering", progress=0, message="")
        report = self._reporter(film["id"], lambda done: self.store.update_short(short["id"], progress=done))
        try:
            self.steps.render(film, short, self._ready(short), report)
            self._still_wanted(film["id"])
        except Exception as error:
            if isinstance(error, media.Cancelled) or not self.places.work_disk_ready():
                self.store.update_short(short["id"], status="queued", progress=0)
                raise
            self.store.update_short(short["id"], status="error", message=str(error)[:300] or "Nieoczekiwany błąd.")
            if isinstance(error, render.BadReel):
                self.store.update_short(short["id"], opening=None)  # ponowna próba poszuka innego początku
            self.store.log("Shorts", f"Rolka „{short['title']}” się nie wyrenderowała.", why=str(error)[:300],
                           todo="Kliknij „Spróbuj ponownie” przy filmie.", details=traceback.format_exc())
            return
        self.store.update_short(short["id"], status="waiting_folder", progress=1)
        self._deliver(short)

    # --- zapis do folderu ----------------------------------------------------------------------------------------

    def _ready(self, short):
        return self.places.ready / f"{short['film_id']}_{short['id']}.mp4"

    def _deliver(self, short):
        try:
            target = render.deliver(self._ready(short), self.settings.get("render_folder"), short["title"])
        except render.FolderUnavailable as error:
            self.store.update_short(short["id"], status="waiting_folder", message=str(error))
            return False
        self.store.update_short(short["id"], status="done", file=str(target), message="")
        if short["file"] and Path(short["file"]) != target:
            try:
                Path(short["file"]).unlink(missing_ok=True)
            except OSError as error:
                self.store.log("Shorts", f"Poprzednia wersja rolki „{short['title']}” została w folderze.", why=str(error), todo="Usuń ją ręcznie.")
        return True

    def _deliver_waiting(self):
        """Rolki, które czekają na folder. Bez renderowania od nowa."""
        if self._clock() < self._next_delivery:
            return False
        self._next_delivery = self._clock() + FOLDER_EVERY
        moved = False
        for film in self.store.films():
            for short in self.store.shorts(film["id"]):
                if short["status"] != "waiting_folder":
                    continue
                if self._ready(short).exists():
                    moved = self._deliver(short) or moved
                else:
                    self.store.update_short(short["id"], status="queued", progress=0, message="")
                    self.store.update_film(film["id"], status="queued")
                    moved = True
        return moved

    def _clean(self, film_id):
        for folder, pattern in ((self.places.films, f"{film_id}.*"), (self.places.ready, f"{film_id}_*.mp4")):
            for file in folder.glob(pattern):
                file.unlink(missing_ok=True)
        shutil.rmtree(self.places.tmp / film_id, ignore_errors=True)

    # --- gdy coś pójdzie nie tak ---------------------------------------------------------------------------------

    def _wait(self, film, seconds, message, **fields):
        self.store.update_film(film["id"], status="waiting", message=message, retry_at=self._clock() + seconds, **fields)

    def _failed(self, film, error):
        attempts = film["attempts"] + 1
        if not self.places.work_disk_ready():
            self._wait(film, 0, f"Podłącz dysk {self.places.disk_name}. Praca ruszy sama.")
        elif isinstance(error, tuple(FOR_THE_USER)):
            self._give_up(film, str(error), next(todo for kind, todo in FOR_THE_USER.items() if isinstance(error, kind)))
        elif isinstance(error, Missing):
            self._give_up(film, str(error), "Zainstaluj to na tym Macu i kliknij „Spróbuj ponownie”.")
        elif isinstance(error, (youtube.DownloadFailed, gemini.GeminiError)) and not self.steps.online():
            self._wait(film, 60, "Brak internetu. Praca ruszy sama.")
        elif isinstance(error, gemini.GeminiBusy):
            self._wait(film, max(60, error.retry_after), str(error))
        elif isinstance(error, (youtube.DownloadFailed, gemini.GeminiError)) and attempts < ATTEMPTS:
            self._wait(film, 30 * 4 ** film["attempts"], f"{error} Spróbuję jeszcze raz.", attempts=attempts)
        elif isinstance(error, (youtube.DownloadFailed, gemini.GeminiError)):
            self._give_up(film, str(error), "Kliknij „Spróbuj ponownie” za jakiś czas.")
        else:
            self._give_up(film, "Nieoczekiwany błąd. Szczegóły są w dzienniku.", "Kliknij „Spróbuj ponownie”.")

    def _give_up(self, film, message, todo):
        self.store.update_film(film["id"], status="error", message=message)
        self.store.log("Shorts", f"Film „{(self.store.film(film['id']) or film)['title'] or film['url']}” się zatrzymał.",
                       why=message, todo=todo, details=traceback.format_exc())
