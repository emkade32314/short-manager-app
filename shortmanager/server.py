"""HTTP: strona, API i zasady, kogo wpuścić.

Dla samego Maca słucha gniazdo na 127.0.0.1. Telefon i drugi komputer wchodzą osobnym gniazdem (`remote`), które każdą
prośbę sprawdza po ciasteczku zapamiętanego urządzenia. To gniazdo decyduje, kto jest kim, a nie nagłówki.
"""
import json
import re
import traceback
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import devices, gemini, guidelines, links, network, youtube
from .app import GET, ONLY_ON_THE_MAC, POST, Refused, text_of

WEB = Path(__file__).resolve().parent / "web"
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
PAIR_PAGES = {"/": ("pair.html", "text/html"), "/pair.js": ("pair.js", "text/javascript"), "/style.css": PAGES["/style.css"]}
MAX_BODY = 200_000
BIG_BODY = {"/api/guidelines": 12_000_000}  # dokument Word ze zdjęciami
COOKIE = "sm_device"
REMEMBER = 400 * 24 * 3600  # dłużej przeglądarki nie pozwalają


@dataclass
class Reply:
    content: bytes
    kind: str = "application/json"
    status: int = 200
    headers: dict = field(default_factory=dict)


def as_json(value, **more):
    return Reply(json.dumps(value, ensure_ascii=False).encode(), **more)


def _page(name, kind):
    return Reply((WEB / name).read_bytes(), kind)


def _remember(secret):
    return {"Set-Cookie": f"{COOKIE}={secret}; Max-Age={REMEMBER}; Path=/; HttpOnly; SameSite=Lax"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app, remote = None, False
    timeout = 75  # cichy telefon nie trzyma wątku bez końca

    def do_GET(self):
        self._answer(self._get)

    def do_POST(self):
        self._answer(self._post)

    def _get(self):
        if self.path in PAGES:
            page = _page(*PAGES[self.path])
            if self.remote and self.path == "/":
                page.headers = _remember(self._secret())  # każda wizyta przedłuża ważność
            return page
        if self.path == "/api/state":
            return {**self.app.state(), "device": self.device and self.device["id"]}
        if self.path in GET:
            return GET[self.path](self.app)
        if match := re.fullmatch(r"/api/ideas/(\d+)", self.path):
            return self.app.idea(match[1])
        raise Refused(404, "Nie ma takiej strony.")

    def _post(self):
        body = self._body()
        for pattern, action in POST:
            if match := re.fullmatch(pattern, self.path):
                return action(self.app, body, *match.groups())
        raise Refused(404, "Nie ma takiej czynności.")

    def _pair(self):
        body = self._body()
        try:
            secret = self.app.devices.pair(text_of(body, "code"), text_of(body, "name"))
        except devices.WrongCode as error:
            raise Refused(400, str(error)) from error
        return as_json({}, headers=_remember(secret))

    def _body(self):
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
        return body

    # --- kogo wpuścić --------------------------------------------------------------------------------------------

    def _own_page(self):
        """Obca strona otwarta w przeglądarce nie może sterować programem."""
        host, origin = self.headers.get("Host") or "", self.headers.get("Origin")
        if self.remote:
            return network.own_name(host) and origin in (None, f"http://{host}")
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        return host in hosts and (origin is None or origin in {f"http://{h}" for h in hosts})

    def _secret(self):
        found = re.search(rf"(?:^|;\s*){COOKIE}=([\w-]{{20,100}})(?:;|$)", self.headers.get("Cookie") or "")
        return found and found[1]

    def _let_in(self, work):
        """Praca, którą wolno zrobić temu, kto pyta."""
        self.device = None
        if not self._own_page():
            raise Refused(403, "Ten adres nie ma dostępu do programu.")
        if not self.remote:
            return work
        self.device = self.app.devices.check(self._secret())
        if self.command == "POST" and self.path == "/api/pair":
            return self._pair
        if not self.device:
            if self.command == "GET" and self.path in PAIR_PAGES:
                return lambda: _page(*PAIR_PAGES[self.path])
            raise Refused(401, "Podłącz to urządzenie kodem z Maca.")
        if re.fullmatch(ONLY_ON_THE_MAC, self.path):
            raise Refused(403, "To działa tylko na Macu, na którym jest program.")
        return work

    # --- odpowiedź -----------------------------------------------------------------------------------------------

    def _answer(self, work):
        result, status = None, 200
        try:
            result = self._let_in(work)()
        except Refused as refused:
            result, status = {"error": str(refused)}, refused.status
        except (guidelines.BadGuidelines, links.BadLink, youtube.VideoUnavailable) as error:
            result, status = {"error": str(error)}, 400
        except (gemini.GeminiError, youtube.DownloadFailed) as error:
            result, status = {"error": str(error)}, 502
        except Exception:
            self.app.store.log("Ekran", "Program nie poradził sobie z kliknięciem.", todo="Spróbuj jeszcze raz.", details=traceback.format_exc())
            result, status = {"error": "Coś poszło nie tak. Szczegóły są w dzienniku."}, 500
        reply = result if isinstance(result, Reply) else as_json(result, status=status)
        self.send_response(reply.status)
        self.send_header("Content-Type", f"{reply.kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(reply.content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        for name, value in reply.headers.items():
            self.send_header(name, value)
        if reply.status >= 400:
            self.close_connection = True  # reszta nieprzeczytanej treści nie może udawać następnej prośby
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(reply.content)

    def log_message(self, *args):
        pass


def make_server(app, port, *, remote=False, address=None):
    """Serwer dla tego Maca albo (`remote`) dla urządzeń z sieci. Oba mogą słuchać na tym samym porcie."""
    handler = type("AppHandler", (Handler,), {"app": app, "remote": remote})
    server = ThreadingHTTPServer((address or ("0.0.0.0" if remote else "127.0.0.1"), port), handler)
    server.daemon_threads = True
    return server
