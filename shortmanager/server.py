"""HTTP: strona, API i zasady, kogo wpuścić.

Dla samego Maca słucha gniazdo na 127.0.0.1. Telefon i drugi komputer wchodzą osobnym gniazdem (`remote`), które każdą
prośbę sprawdza po ciasteczku zapamiętanego urządzenia. To gniazdo decyduje, kto jest kim, a nie nagłówki.
"""
import json
import os
import re
import sys
import traceback
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import devices, gemini, guidelines, links, network, notify, photos, template, youtube
from .app import FILES, GET, ONLY_ON_THE_MAC, POST, Refused, text_of

WEB = Path(__file__).resolve().parent / "web"
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
PAIR_PAGES = {"/": ("pair.html", "text/html"), "/pair.js": ("pair.js", "text/javascript"), "/style.css": PAGES["/style.css"]}
MAX_BODY = 200_000
BIG_BODY = {"/api/guidelines": 12_000_000, "/api/template": 40_000_000, "/api/faces": 40_000_000}  # pliki z dysku albo telefonu
PICTURES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
FILE_KINDS = {".mp4": "video/mp4", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav"}
PORTION = 256 * 1024
COOKIE = "sm_device"
REMEMBER = 400 * 24 * 3600  # dłużej przeglądarki nie pozwalają


SENT = object()  # odpowiedź już poszła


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


def span(asked, size):
    """Zakres z nagłówka Range jako (początek, koniec). Cały plik, gdy zakresu nie ma albo jest dziwny, None, gdy leży poza plikiem."""
    found = re.fullmatch(r"bytes=(\d*)-(\d*)", asked or "")
    if not found or found[0] == "bytes=-":
        return 0, size
    first, last = (int(n) if n else None for n in found.groups())
    if first is None:
        return (max(0, size - last), size) if last and size else None
    if last is not None and last < first:
        return 0, size
    return (first, min(size, size if last is None else last + 1)) if first < size else None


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
        if self.path == "/api/report":
            return Reply(self.app.report().encode(), "text/plain", headers={"Content-Disposition": 'attachment; filename="short-manager-raport.txt"'})
        if match := re.fullmatch(r"/api/ideas/(\d+)", self.path):
            return self.app.idea(match[1])
        if match := re.fullmatch(r"/api/faces/([^/]+)", self.path):
            photo = self.app.face(match[1])
            return Reply(photo.read_bytes(), PICTURES[photo.suffix.lower()], headers={"Cache-Control": "private, max-age=86400"})
        for pattern, find in FILES:
            if match := re.fullmatch(pattern, self.path):
                return self._send_file(find(self.app, *match.groups()))
        raise Refused(404, "Nie ma takiej strony.")

    def _post(self):
        self.app.updates.touched()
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
        except (guidelines.BadGuidelines, template.TemplateError, photos.BadPhoto, notify.BadAddress, links.BadLink, youtube.VideoUnavailable) as error:
            result, status = {"error": str(error)}, 400
        except (gemini.GeminiError, youtube.DownloadFailed) as error:
            result, status = {"error": str(error)}, 502
        except Exception:
            self.app.store.log("Ekran", "Program nie poradził sobie z kliknięciem.", todo="Spróbuj jeszcze raz.", details=traceback.format_exc())
            result, status = {"error": "Coś poszło nie tak. Szczegóły są w dzienniku."}, 500
        if result is SENT:
            return
        reply = result if isinstance(result, Reply) else as_json(result, status=status)
        self._head(reply.status, {"Content-Type": reply.kind if reply.kind.startswith("image/") else f"{reply.kind}; charset=utf-8", "Content-Length": len(reply.content), "Cache-Control": "no-store",
                                  "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'", **reply.headers})
        self.wfile.write(reply.content)

    def _head(self, status, headers):
        self.send_response(status)
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in headers.items():
            self.send_header(name, str(value))
        if status >= 400:
            self.close_connection = True  # reszta nieprzeczytanej treści nie może udawać następnej prośby
            self.send_header("Connection", "close")
        self.end_headers()

    def _send_file(self, file):
        """Plik do zapisania na urządzeniu. Przerwane pobieranie rusza dalej, chyba że plik się w międzyczasie zmienił."""
        self.app.updates.touched()
        with open(file, "rb") as source:
            facts = os.fstat(source.fileno())
            size, mark = facts.st_size, f'"{facts.st_size}-{facts.st_mtime_ns}"'
            same = self.headers.get("If-Range") in (None, mark)
            part = span(self.headers.get("Range") if same else None, size)
            if part is None:
                return as_json({"error": "Tego kawałka pliku nie ma."}, status=416, headers={"Content-Range": f"bytes */{size}"})
            start, end = part
            headers = {"Content-Type": FILE_KINDS.get(file.suffix.lower(), "application/octet-stream"), "Content-Length": end - start, "Accept-Ranges": "bytes",
                       "ETag": mark, "Cache-Control": "private, no-cache", "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(file.name)}"}
            whole = (start, end) == (0, size)
            self._head(200 if whole else 206, headers if whole else {**headers, "Content-Range": f"bytes {start}-{end - 1}/{size}"})
            source.seek(start)
            try:
                while start < end and (portion := source.read(min(PORTION, end - start))):
                    self.wfile.write(portion)
                    start += len(portion)
            except (ConnectionError, TimeoutError):
                pass  # ktoś przerwał pobieranie
            if start < end:
                self.close_connection = True  # obiecana długość nie wyszła, więc to połączenie jest już do niczego
        return SENT

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), (ConnectionError, TimeoutError)):  # zerwane połączenie to nic niezwykłego
            super().handle_error(request, client_address)


def make_server(app, port, *, remote=False, address=None):
    """Serwer dla tego Maca albo (`remote`) dla urządzeń z sieci. Oba mogą słuchać na tym samym porcie."""
    handler = type("AppHandler", (Handler,), {"app": app, "remote": remote})
    return Server((address or ("0.0.0.0" if remote else "127.0.0.1"), port), handler)
