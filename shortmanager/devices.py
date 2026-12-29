"""Podłączone telefony i komputery: jednorazowe kody i zapamiętane urządzenia."""
import hashlib
import hmac
import secrets
import threading
import time

CODE_LASTS = 15 * 60
TRIES = 5
MAX_NAME = 40


class WrongCode(Exception):
    """Kod nie pasuje. Treść jest dla człowieka."""


def _hash(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


class Devices:
    """Sekret zna tylko urządzenie, w bazie jest jego skrót. Kod żyje w pamięci, więc restart go unieważnia."""

    def __init__(self, store, clock=time.time):
        self.store, self._clock = store, clock
        self._lock, self._code, self._tries = threading.Lock(), None, 0

    def new_code(self):
        with self._lock:
            self._code, self._tries = {"code": f"{secrets.randbelow(1_000_000):06d}", "expires": self._clock() + CODE_LASTS}, 0
            return dict(self._code)

    def code(self):
        """Kod, który jeszcze działa, albo None."""
        with self._lock:
            return dict(self._code) if self._valid() else None

    def forget_code(self):
        with self._lock:
            self._code = None

    def _valid(self):
        if self._code and self._clock() > self._code["expires"]:
            self._code = None
        return self._code is not None

    def pair(self, code, name):
        """Zamienia kod na sekret urządzenia."""
        with self._lock:
            if not self._valid():
                raise WrongCode("Ten kod już nie działa. Pokaż nowy na Macu: Ustawienia, Urządzenia.")
            if not hmac.compare_digest("".join(code.split()).encode(), self._code["code"].encode()):
                self._tries += 1
                if self._tries >= TRIES:
                    self._code = None
                    self.store.log("Urządzenia", "Ktoś kilka razy wpisał zły kod, więc kod przestał działać.", todo="Jeśli to Ty, pokaż nowy kod.")
                raise WrongCode("Zły kod.")
            self._code = None
            secret = secrets.token_urlsafe(32)
            self.store.add_device(self._free_name(" ".join(name.split())[:MAX_NAME].strip() or "Urządzenie"), _hash(secret), self._clock())
            return secret

    def _free_name(self, name):
        taken, number, free = {d["name"] for d in self.all()}, 1, name
        while free in taken:
            number += 1
            free = f"{name} ({number})"
        return free

    def check(self, secret):
        """Urządzenie z tym sekretem albo None. Przy okazji zapisuje, kiedy było ostatnio."""
        found = self.store.device(_hash(secret)) if secret else None
        if found and self._clock() - found["seen"] > 60:
            self.store.see_device(found["id"], self._clock())
        return found

    def all(self):
        return self.store.devices()

    def remove(self, device_id):
        self.store.remove_device(device_id)
