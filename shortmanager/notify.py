"""Powiadomienia na telefon przez aplikację ntfy albo Bark."""
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import network
from .store import hide_paths, scrub

BARK = "api.day.app"
EXPECTED = "To nie jest adres z aplikacji ntfy ani Bark. Wygląda tak: https://ntfy.sh/nazwa albo https://api.day.app/klucz."
AGAIN = 60      # co ile sekund ponawiać, gdy nie ma internetu
TRIES = 120     # po dwóch godzinach wiadomość nikogo już nie obchodzi
LONG = 180      # krótszą pracę człowiek widzi na ekranie


class BadAddress(Exception):
    """Pod taki adres nie da się wysłać. Treść jest dla człowieka."""


class Rejected(Exception):
    """Serwer powiadomień nie przyjmuje wiadomości pod ten adres."""


class Later(Exception):
    """Teraz się nie udało, ale za chwilę może się udać."""


def address(text):
    """Adres z aplikacji ntfy albo Bark w jednej, krótkiej postaci."""
    text = text.strip()
    try:
        parts = urllib.parse.urlsplit(text if "://" in text else f"https://{text}")
        parts.port  # zły numer portu to też zły adres
    except ValueError:
        raise BadAddress(EXPECTED) from None
    path = [p for p in parts.path.split("/") if p]
    where = parts.netloc.lower()
    safe = parts.scheme == "https" or (parts.scheme == "http" and network.own_name(where))
    if not safe or not where or "." not in where or "@" in where or not path or not re.fullmatch(r"[\w-]{1,64}", path[0], re.ASCII) or (len(path) > 1 and where != BARK):
        raise BadAddress(EXPECTED)
    return f"{parts.scheme}://{where}/{path[0]}"


def place(target):
    return urllib.parse.urlsplit(target).netloc


def _message(target, title, text):
    """Dokąd i co wysłać. Bark i ntfy chcą tego samego w innych polach."""
    base, _, name = target.rpartition("/")
    if place(target) == BARK:
        return f"{base}/push", {"device_key": name, "title": title, "body": text, "group": "Short Manager", "isArchive": 1}
    return base, {"topic": name, "title": title, "message": text}


def post(url, body):
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "User-Agent": "ShortManager"})
    try:
        urllib.request.urlopen(request, timeout=15).close()
    except urllib.error.HTTPError as error:
        raise (Later if error.code in (408, 429) or error.code >= 500 else Rejected)(f"odpowiedź {error.code}") from error
    except (OSError, http.client.HTTPException) as error:
        raise Later("brak połączenia") from error


@dataclass(eq=False)
class _Letter:
    target: str
    title: str
    text: str
    due: float
    tries: int = 0


class Notifier:
    def __init__(self, settings, store, send=post, clock=time.time):
        self._settings, self._store, self._send, self._clock = settings, store, send, clock
        self._lock, self._letters = threading.Lock(), []
        self._wake, self._stopping = threading.Event(), threading.Event()

    def tell(self, title, text):
        """Wysyła w tle pod każdy zapisany adres."""
        title, text = (hide_paths(scrub(t)) for t in (title, text))
        with self._lock:
            self._letters += [_Letter(target, title[:200], text[:1000], self._clock()) for target in self._settings.get("notify_targets")]
        self._wake.set()

    def finished(self, job, title, text):
        """Koniec pracy z kolejki. O krótkiej nie warto pisać."""
        if self._clock() - job["created"] >= LONG:
            self.tell(title, text)

    def test(self):
        """Próbna wiadomość od razu. Mówi, który adres nie działa."""
        for target in self._settings.get("notify_targets"):
            try:
                self._send(*_message(target, "Short Manager", "Powiadomienia działają."))
            except (Rejected, Later) as error:
                raise Rejected(f"Nie udało się wysłać przez {place(target)}: {error}.") from error

    def waiting(self):
        return len(self._letters)

    def tick(self):
        with self._lock:
            due = [letter for letter in self._letters if letter.due <= self._clock()]
        for letter in due:
            try:
                self._send(*_message(letter.target, letter.title, letter.text))
            except Later as error:
                letter.tries, letter.due = letter.tries + 1, self._clock() + AGAIN
                if letter.tries < TRIES:
                    continue
                self._report(letter, error)
            except Rejected as error:
                self._report(letter, error)
            with self._lock:
                self._letters.remove(letter)

    def _report(self, letter, error):
        self._store.log("Powiadomienia", f"Powiadomienie przez {place(letter.target)} nie doszło.", why=str(error), todo="Sprawdź adres w Ustawieniach.")

    def start(self):
        self._stopping.clear()
        threading.Thread(target=self._loop, name="Powiadomienia", daemon=True).start()

    def stop(self):
        self._stopping.set()
        self._wake.set()

    def _loop(self):
        while not self._stopping.is_set():
            self.tick()
            self._wake.wait(5 if self._letters else None)
            self._wake.clear()
