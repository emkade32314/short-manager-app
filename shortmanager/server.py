"""Serwer ekranu: strona i małe API. Słucha tylko na tym Macu."""
import base64
import json
import re
import subprocess
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import VERSION, gemini, guidelines, ideas, links, youtube
from .pipeline import pieces_length

WEB = Path(__file__).resolve().parent / "web"
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
MAX_BODY = 200_000
BIG_BODY = {"/api/guidelines": 12_000_000}  # dokument Word ze zdjęciami
MODELS = {"model": "shorts_models", "ideas_model": "ideas_models"}
FILM_FIELDS = ("id", "url", "title", "duration", "status", "progress", "message", "retry_at")
SHORT_FIELDS = ("id", "part", "title", "start_s", "status", "progress", "message")
DOWNLOAD_FIELDS = ("id", "url", "platform", "title", "kind", "lines", "status", "progress", "message", "count", "retry_at")
FOLDERS = {"render_folder": "Folder na gotowe rolki", "downloads_folder": "Folder na pobrane pliki"}
JOB_FIELDS = ("id", "topic", "status", "message", "retry_at")


class Refused(Exception):
    """Prośba, której nie da się spełnić. Treść jest dla człowieka."""

    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def reveal_in_finder(file):
    subprocess.run(["open", "-R", file], check=False)


def choose_folder_window(prompt):
    """Systemowe okno wyboru folderu. None, gdy ktoś je zamknie."""
    script = ("tell me to activate", f'return POSIX path of (choose folder with prompt "{prompt}")')
    done = subprocess.run(["osascript", *(part for line in script for part in ("-e", line))], capture_output=True, text=True)
    return done.stdout.strip().rstrip("/") or None


class App:
    """Wszystko, co ekran może zrobić, bez wiedzy o HTTP."""

    def __init__(self, places, settings, store, pipeline, thinker, downloader, *, reveal=reveal_in_finder, choose_folder=choose_folder_window, models=gemini.available):
        self.places, self.settings, self.store = places, settings, store
        self.pipeline, self.thinker, self.downloader = pipeline, thinker, downloader
        self._reveal, self._choose_folder, self._models = reveal, choose_folder, models

    # --- odczyt --------------------------------------------------------------------------------------------------

    def state(self):
        films = []
        for film in self.store.films():
            shorts = [{**{k: s[k] for k in SHORT_FIELDS}, "length": pieces_length(s), "opening": (s["opening"] or {}).get("kind"),
                       "has_file": bool(s["file"])} for s in self.store.shorts(film["id"])]
            films.append({**{k: film[k] for k in FILM_FIELDS}, "shorts": shorts})
        return {"version": VERSION, "disk": self.places.disk_name, "disk_ready": self.places.work_disk_ready(),
                "problems": self._problems(films), "films": films}

    def _problems(self, films):
        found = []
        if not self.places.work_disk_ready():
            found.append({"text": f"Podłącz dysk {self.places.disk_name}. Praca ruszy sama.", "settings": False})
        if not self.settings.get("gemini_keys"):
            found.append({"text": "Dodaj klucz Gemini, żeby program mógł oglądać filmy.", "settings": True})
        if not self.settings.get("render_folder"):
            found.append({"text": "Wybierz folder na gotowe rolki.", "settings": True})
        elif waiting := sum(s["status"] == "waiting_folder" for f in films for s in f["shorts"]):
            found.append({"text": f"Folder na rolki jest niedostępny. Czekające rolki: {waiting}. Trafią tam same, gdy wróci.", "settings": True})
        return found

    def view_settings(self):
        view = self.settings.public()
        return {"render_folder": view["render_folder"], "downloads_folder": view["downloads_folder"] or str(self.places.downloads), "gemini_keys": view["gemini_keys"], "guidelines": self._guidelines(),
                **{name: next(iter(view[key]), "") for name, key in MODELS.items()}}

    def _guidelines(self):
        try:
            text = guidelines.read(self.places.guidelines)
        except guidelines.BadGuidelines:
            text = ""
        return {"title": text.split("\n")[0].removeprefix("# "), "points": len(guidelines.checklist(text)),
                "previous": self.places.guidelines_before.exists()}

    def ideas(self):
        """Same nazwy. Cały pomysł daje dopiero `idea`."""
        return {"jobs": [{k: job[k] for k in JOB_FIELDS} for job in self.store.idea_jobs()], "guidelines": self.places.guidelines.exists(),
                "ideas": [{"id": i["id"], "title": i["title"], "done": bool(i["done"])} for i in self.store.ideas()]}

    def idea(self, idea_id):
        found = self.store.idea(int(idea_id))
        if not found:
            raise Refused(404, "Tego pomysłu już nie ma.")
        return {"id": found["id"], "title": found["title"], "done": bool(found["done"]), "body": found["body"], "text": ideas.as_text(found["body"])}

    def downloads(self):
        return {"downloads": [{**{k: d[k] for k in DOWNLOAD_FIELDS}, "has_file": bool(d["files"])} for d in self.store.downloads()]}

    def models(self):
        keys = self.settings.get("gemini_keys")
        return {"models": self._models(keys[0]) if keys else []}

    def journal(self):
        return {"entries": self.store.journal()}

    # --- zmiany --------------------------------------------------------------------------------------------------

    def add_films(self, body):
        return self.pipeline.add(_text(body, "text"))

    def film_action(self, film_id, action):
        getattr(self.pipeline, action)(film_id)
        return {}

    def rename(self, short_id, body):
        try:
            self.pipeline.retitle(int(short_id), _text(body, "title"))
        except ValueError as error:
            raise Refused(400, str(error)) from error
        return {}

    def reveal(self, short_id):
        return self._show((self.store.short(int(short_id)) or {}).get("file"))

    def _show(self, file):
        if not file or not Path(file).exists():
            raise Refused(404, "Tego pliku nie ma już w folderze.")
        self._reveal(file)
        return {}

    def look_at_link(self, body):
        return self.downloader.look(_text(body, "text"))

    def add_download(self, body):
        lines = body.get("lines")
        if type(lines) is not int:
            raise Refused(400, "Wybierz jakość z listy.")
        return {"id": self.downloader.add(_text(body, "url"), _text(body, "kind"), lines)}

    def download_action(self, download_id, action):
        if action == "reveal":
            return self._show(next(iter((self.store.download(int(download_id)) or {}).get("files") or []), None))
        getattr(self.downloader, action)(int(download_id))
        return {}

    def ask_for_ideas(self, body):
        return {"id": self.thinker.ask(_text(body, "topic"))}

    def job_action(self, job_id, action):
        getattr(self.thinker, action)(int(job_id))
        return {}

    def idea_action(self, idea_id, action):
        self.idea(idea_id)
        if action == "remove":
            self.store.remove_idea(int(idea_id))
        else:
            self.store.update_idea(int(idea_id), done=int(action == "done"))
        return {}

    def new_guidelines(self, body):
        try:
            guidelines.replace(self.places, base64.b64decode(_text(body, "file"), validate=True))
        except ValueError as error:
            raise Refused(400, "Ten plik nie doszedł w całości. Spróbuj jeszcze raz.") from error
        return self.view_settings()

    def old_guidelines(self):
        guidelines.restore(self.places)
        return self.view_settings()

    def change_settings(self, body):
        if len(body) != 1:
            raise Refused(400, "Nieznane ustawienie.")
        name = next(iter(body))
        value = _text(body, name).strip()
        keys = self.settings.get("gemini_keys")
        if name == "add_gemini_key":
            if not value or value in keys:
                raise Refused(400, "Ten klucz już jest dodany." if value else "Wklej klucz.")
            try:
                self._models(value)
            except gemini.GeminiError as error:
                raise Refused(400, str(error)) from error
            self.settings.update({"gemini_keys": [*keys, value]})
        elif name == "remove_gemini_key":
            self.settings.update({"gemini_keys": [k for k in keys if k[-4:] != value]})
        elif name in MODELS:
            self.settings.update({MODELS[name]: [value, *(m for m in gemini.DEFAULT_MODELS if m != value)] if value else []})
        else:
            raise Refused(400, "Nieznane ustawienie.")
        return self._changed()

    def pick_folder(self, body):
        which = _text(body, "which")
        if which not in FOLDERS:
            raise Refused(400, "Nieznane ustawienie.")
        if folder := self._choose_folder(FOLDERS[which]):
            self.settings.update({which: folder})
            return self._changed()
        return self.view_settings()

    def _changed(self):
        """Po zmianie ustawień to, co czekało, może spróbować od razu."""
        self.store.end_waiting()
        for worker in (self.pipeline, self.thinker, self.downloader):
            worker.wake()
        return self.view_settings()


def _text(body, name):
    if not isinstance(body.get(name), str):
        raise Refused(400, "Brakuje treści.")
    return body[name]


GET = {"/api/state": App.state, "/api/ideas": App.ideas, "/api/downloads": App.downloads, "/api/settings": App.view_settings, "/api/models": App.models, "/api/journal": App.journal}
POST = [
    (r"/api/films", lambda app, body: app.add_films(body)),
    (r"/api/films/([\w-]{11})/(retry|remove)", lambda app, body, film, action: app.film_action(film, action)),
    (r"/api/shorts/(\d+)/title", lambda app, body, short: app.rename(short, body)),
    (r"/api/shorts/(\d+)/reveal", lambda app, body, short: app.reveal(short)),
    (r"/api/ideas", lambda app, body: app.ask_for_ideas(body)),
    (r"/api/ideas/(\d+)/(done|undone|remove)", lambda app, body, idea, action: app.idea_action(idea, action)),
    (r"/api/idea-jobs/(\d+)/(retry|cancel)", lambda app, body, job, action: app.job_action(job, action)),
    (r"/api/links", lambda app, body: app.look_at_link(body)),
    (r"/api/downloads", lambda app, body: app.add_download(body)),
    (r"/api/downloads/(\d+)/(retry|remove|reveal)", lambda app, body, download, action: app.download_action(download, action)),
    (r"/api/guidelines", lambda app, body: app.new_guidelines(body)),
    (r"/api/guidelines/restore", lambda app, body: app.old_guidelines()),
    (r"/api/settings", lambda app, body: app.change_settings(body)),
    (r"/api/settings/choose-folder", lambda app, body: app.pick_folder(body)),
]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app = None

    def do_GET(self):
        self._answer(self._get)

    def do_POST(self):
        self._answer(self._post)

    def _get(self):
        if self.path in PAGES:
            name, kind = PAGES[self.path]
            return (WEB / name).read_bytes(), kind
        if self.path in GET:
            return GET[self.path](self.app)
        if match := re.fullmatch(r"/api/ideas/(\d+)", self.path):
            return self.app.idea(match[1])
        raise Refused(404, "Nie ma takiej strony.")

    def _post(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refused(400, "Zła długość treści.") from None
        limit = BIG_BODY.get(self.path, MAX_BODY)
        raw = self.rfile.read(min(max(size, 0), max(limit, 10 * MAX_BODY)))  # przed odmową, bo inaczej połączenie się zrywa
        if not 0 <= size <= limit:
            raise Refused(413, "Ten plik jest za duży." if self.path in BIG_BODY else "Za dużo tekstu naraz.")
        if self.headers.get_content_type() != "application/json":
            raise Refused(415, "Potrzebny jest JSON.")
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise Refused(400, "Nieczytelna treść.")
        for pattern, action in POST:
            if match := re.fullmatch(pattern, self.path):
                return action(self.app, body, *match.groups())
        raise Refused(404, "Nie ma takiej czynności.")

    def _own_page(self):
        """Obca strona otwarta w przeglądarce nie może sterować programem."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in {f"http://{h}" for h in hosts})

    def _answer(self, work):
        try:
            if not self._own_page():
                raise Refused(403, "Ten adres nie ma dostępu do programu.")
            result, status = work(), 200
        except Refused as refused:
            result, status = {"error": str(refused)}, refused.status
        except (guidelines.BadGuidelines, links.BadLink, youtube.VideoUnavailable) as error:
            result, status = {"error": str(error)}, 400
        except (gemini.GeminiError, youtube.DownloadFailed) as error:
            result, status = {"error": str(error)}, 502
        except Exception:
            self.app.store.log("Ekran", "Program nie poradził sobie z kliknięciem.", todo="Spróbuj jeszcze raz.", details=traceback.format_exc())
            result, status = {"error": "Coś poszło nie tak. Szczegóły są w dzienniku."}, 500
        content, kind = result if isinstance(result, tuple) else (json.dumps(result, ensure_ascii=False).encode(), "application/json")
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        if status >= 400:
            self.close_connection = True  # reszta nieprzeczytanej treści nie może udawać następnej prośby
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *args):
        pass


def make_server(app, port):
    handler = type("AppHandler", (Handler,), {"app": app})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server
