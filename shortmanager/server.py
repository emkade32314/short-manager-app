"""Serwer ekranu: strona i małe API. Słucha tylko na tym Macu."""
import json
import re
import subprocess
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import VERSION, gemini
from .pipeline import pieces_length

WEB = Path(__file__).resolve().parent / "web"
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
MAX_BODY = 200_000
FILM_FIELDS = ("id", "url", "title", "duration", "status", "progress", "message", "retry_at")
SHORT_FIELDS = ("id", "part", "title", "start_s", "status", "progress", "message")


class Refused(Exception):
    """Prośba, której nie da się spełnić. Treść jest dla człowieka."""

    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def reveal_in_finder(file):
    subprocess.run(["open", "-R", file], check=False)


def choose_folder_window():
    """Systemowe okno wyboru folderu. None, gdy ktoś je zamknie."""
    script = ("tell me to activate", 'return POSIX path of (choose folder with prompt "Folder na gotowe rolki")')
    done = subprocess.run(["osascript", *(part for line in script for part in ("-e", line))], capture_output=True, text=True)
    return done.stdout.strip().rstrip("/") or None


class App:
    """Wszystko, co ekran może zrobić, bez wiedzy o HTTP."""

    def __init__(self, places, settings, store, pipeline, *, reveal=reveal_in_finder, choose_folder=choose_folder_window, models=gemini.available):
        self.places, self.settings, self.store, self.pipeline = places, settings, store, pipeline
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
        return {"render_folder": view["render_folder"], "gemini_keys": view["gemini_keys"], "model": next(iter(view["shorts_models"]), "")}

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
        short = self.store.short(int(short_id))
        if not short or not short["file"] or not Path(short["file"]).exists():
            raise Refused(404, "Tego pliku nie ma już w folderze.")
        self._reveal(short["file"])
        return {}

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
        elif name == "model":
            self.settings.update({"shorts_models": [value, *(m for m in gemini.DEFAULT_MODELS if m != value)] if value else []})
        else:
            raise Refused(400, "Nieznane ustawienie.")
        self.pipeline.wake()
        return self.view_settings()

    def pick_folder(self):
        if folder := self._choose_folder():
            self.settings.update({"render_folder": folder})
            self.pipeline.wake()
        return self.view_settings()


def _text(body, name):
    if not isinstance(body.get(name), str):
        raise Refused(400, "Brakuje treści.")
    return body[name]


GET = {"/api/state": App.state, "/api/settings": App.view_settings, "/api/models": App.models, "/api/journal": App.journal}
POST = [
    (r"/api/films", lambda app, body: app.add_films(body)),
    (r"/api/films/([\w-]{11})/(retry|remove)", lambda app, body, film, action: app.film_action(film, action)),
    (r"/api/shorts/(\d+)/title", lambda app, body, short: app.rename(short, body)),
    (r"/api/shorts/(\d+)/reveal", lambda app, body, short: app.reveal(short)),
    (r"/api/settings", lambda app, body: app.change_settings(body)),
    (r"/api/settings/choose-folder", lambda app, body: app.pick_folder()),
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
        raise Refused(404, "Nie ma takiej strony.")

    def _post(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refused(400, "Zła długość treści.") from None
        raw = self.rfile.read(min(max(size, 0), 10 * MAX_BODY))  # przed odmową, bo inaczej połączenie się zrywa
        if not 0 <= size <= MAX_BODY:
            raise Refused(413, "Za dużo tekstu naraz.")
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
        except gemini.GeminiError as error:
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
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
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
