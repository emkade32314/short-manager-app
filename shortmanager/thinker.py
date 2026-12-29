"""Pomysły w tle: jeden wątek obok kolejki filmów, żeby pomysły nie czekały na render.

Każdy krok zapisuje wynik w zleceniu. Po przerwie na limit Gemini albo po restarcie nic nie dzieje się drugi raz.
"""
import re
import threading
import time
import traceback

from . import gemini, guidelines, ideas, sources
from .sources import Source

ATTEMPTS = 3
WIKI_TRIES = 3
WIKI_WAIT = 120
MAX_TOPIC = 2000
LINK = r"https?://\S+"
FOR_THE_USER = (gemini.GeminiKeyError, guidelines.BadGuidelines, sources.BadLink)


class Thinker:
    def __init__(self, settings, places, store, client=None, online=lambda: True, clock=time.time):
        self.settings, self.places, self.store, self._online, self._clock = settings, places, store, online, clock
        self._client = client or gemini.Clients(settings)
        self._wake, self._stopping, self._thread = threading.Event(), threading.Event(), None

    # --- to, co wywołuje ekran -----------------------------------------------------------------------------------

    def ask(self, topic):
        job = self.store.add_idea_job(topic.strip()[:MAX_TOPIC])
        self._wake.set()
        return job

    def retry(self, job_id):
        job = self.store.idea_job(job_id)
        if job and job["status"] in ("error", "waiting"):
            self.store.update_idea_job(job_id, status="queued", message="", attempts=0, retry_at=None)
            self._wake.set()

    def cancel(self, job_id):
        self.store.remove_idea_job(job_id)

    def wake(self):
        self._wake.set()

    # --- praca w tle ---------------------------------------------------------------------------------------------

    def start(self):
        self._stopping.clear()
        self.recover()
        self._thread = threading.Thread(target=self._loop, name="pomysły", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopping.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=2)

    def recover(self):
        for job in self.store.idea_jobs():
            if job["status"] == "working":
                self.store.update_idea_job(job["id"], status="queued")

    def _loop(self):
        while not self._stopping.is_set():
            try:
                busy = self.tick()
            except Exception:
                self.store.log("Reels", "Nieoczekiwany błąd przy pomysłach.", todo="Uruchom program ponownie.", details=traceback.format_exc())
                busy = False
            if not busy:
                self._wake.wait(2)
                self._wake.clear()

    def tick(self):
        """Jeden krok jednego zlecenia. False, gdy nie ma teraz nic do zrobienia."""
        now = self._clock()
        job = next((j for j in self.store.idea_jobs() if j["status"] != "error" and (j["retry_at"] or 0) <= now), None)
        if not job:
            return False
        try:
            self._advance(job, job["work"] or {})
        except Exception as error:
            if self.store.idea_job(job["id"]):  # odwołane zlecenie nikogo już nie obchodzi
                self._failed(job, error)
        return True

    def _say(self, job, message):
        self.store.update_idea_job(job["id"], status="working", message=message, retry_at=None)

    def _save(self, job, work):
        self.store.update_idea_job(job["id"], work=work)

    def _advance(self, job, work):
        rules = guidelines.read(self.places.guidelines)
        chosen = self.settings.get("ideas_models") or gemini.DEFAULT_MODELS
        client = self._client([*chosen, *(m for m in [gemini.LAST_RESORT] if m not in chosen)])
        topic = " ".join(re.sub(LINK, " ", job["topic"]).split())
        material = Source(**work["material"]) if work.get("material") else None
        if "sketches" not in work:
            self._say(job, "Wymyślam pomysły według wytycznych.")
            link = re.search(LINK, job["topic"])
            material = sources.from_link(link[0]) if link else None
            work["sketches"] = ideas.sketch(client, rules, topic, material, self.store.idea_titles())
            work["material"] = vars(material) if material else None
            self._save(job, work)
        elif len(work.get("found", [])) < len(work["sketches"]):
            self._say(job, "Szukam faktów w Wikipedii.")
            self._find(job, work)
        elif "written" not in work:
            self._say(job, "Rozpisuję pomysły i sprawdzam ciekawostki.")
            found = [[Source(**article) for article in articles] for articles in work["found"]]
            work["written"], work["writer"] = ideas.write(client, rules, work["sketches"], found, material)
            self._save(job, work)
        else:
            self._say(job, "Oceniam pomysły według checklisty.")
            self.store.finish_idea_job(job["id"], ideas.review(client, rules, guidelines.checklist(rules), work["written"], work["writer"], topic, material))

    def _find(self, job, work):
        """Artykuły do kolejnych pomysłów. Gdy Wikipedia długo milczy, pomysły powstają bez źródeł."""
        found, known = work.setdefault("found", []), {}
        try:
            for sketch in work["sketches"][len(found):]:
                for query, lang in sketch["search"]:
                    if (query, lang) not in known:
                        known[query, lang] = [vars(article) for article in sources.wikipedia(query, lang)]
                found.append([article for query, lang in sketch["search"] for article in known[query, lang]])
                if not self.store.idea_job(job["id"]) or self._stopping.is_set():
                    break
        except sources.Unavailable as error:
            work["silent"] = work.get("silent", 0) + 1
            if work["silent"] < WIKI_TRIES:
                self._save(job, work)
                self._wait(job, WIKI_WAIT, str(error))
                return
            found += [[] for _ in work["sketches"][len(found):]]
            self.store.log("Reels", "Wikipedia nie odpowiadała, więc część ciekawostek nie ma źródeł.", why=str(error),
                           todo="Sprawdź je ręcznie albo poproś o nowe pomysły później.")
        self._save(job, work)

    # --- gdy coś pójdzie nie tak ---------------------------------------------------------------------------------

    def _wait(self, job, seconds, message, **fields):
        self.store.update_idea_job(job["id"], status="waiting", message=message, retry_at=self._clock() + seconds, **fields)

    def _failed(self, job, error):
        attempts = self.store.idea_job(job["id"])["attempts"] + 1
        if isinstance(error, FOR_THE_USER):
            self.store.update_idea_job(job["id"], status="error", message=str(error))
        elif isinstance(error, gemini.GeminiError) and not self._online():
            self._wait(job, 60, "Brak internetu. Praca ruszy sama.")
        elif isinstance(error, gemini.GeminiBusy):
            self._wait(job, max(60, error.retry_after), str(error))
        elif isinstance(error, gemini.GeminiError) and attempts < ATTEMPTS:
            fresh = {"work": None} if isinstance(error, ideas.AllRejected) else {}
            self._wait(job, 30 * 4 ** (attempts - 1), f"{error} Spróbuję jeszcze raz.", attempts=attempts, **fresh)
        else:
            expected = isinstance(error, gemini.GeminiError)
            message = str(error) if expected else "Nieoczekiwany błąd. Szczegóły są w dzienniku."
            self.store.update_idea_job(job["id"], status="error", message=message)
            self.store.log("Reels", "Pomysły nie powstały.", why=str(error)[:300], todo="Kliknij „Spróbuj ponownie” w zakładce Reels.",
                           details="".join(traceback.format_exception(error)))
