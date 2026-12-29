"""Aktualizacje: sprawdza wydania na GitHubie, pobiera nowszą wersję i podmienia aplikację, gdy nic się nie dzieje.

Samą podmianę robi `podmien.sh`, bo program nie może wymienić pliku, z którego właśnie działa. Skrypt zostawia wynik
w `wynik.txt`, a program czyta go przy następnym starcie.
"""
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import threading
import time
import traceback
import urllib.request
from pathlib import Path

from . import VERSION, changes

LATEST = "https://api.github.com/repos/emkade32314/short-manager-app/releases/latest"
PACKAGE = "Short-Manager.zip"
IDENTIFIER = "io.github.emkade32314.short-manager"
EVERY = 6 * 3600   # co ile sekund szukać nowej wersji
AGAIN = 3600       # kiedy spróbować znowu, gdy coś nie wyszło
CALM = 600         # tyle sekund nikt nie może niczego klikać, zanim program uruchomi się ponownie
ROOM = 1e9         # paczka, rozpakowana nowa wersja i poprzednia na czas próby
PORTION = 1024 * 1024
SWAP = Path(__file__).resolve().parent / "podmien.sh"


class BadPackage(Exception):
    """Paczka nie jest tym, co miało być pobrane."""


def _fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ShortManager"}), timeout=30)


def _swap(command):
    return subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def check_app(app, version):
    """Czy to na pewno ta aplikacja, w tej wersji i niezmieniona od podpisania."""
    try:
        facts = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException) as error:
        raise BadPackage("to nie jest aplikacja") from error
    if (facts.get("CFBundleIdentifier"), facts.get("CFBundleShortVersionString")) != (IDENTIFIER, version):
        raise BadPackage("w środku jest inna aplikacja albo inna wersja")
    if subprocess.run(["codesign", "--verify", "--deep", "--strict", f'-R=identifier "{IDENTIFIER}"', app], capture_output=True).returncode:
        raise BadPackage("podpis się nie zgadza")


class Updates:
    def __init__(self, places, store, app, *, working=lambda: False, port=0, args=(), parent=None, latest=LATEST, fetch=_fetch, clock=time.time, swap=_swap):
        """`app` to aplikacja, która teraz działa (None ze źródeł), `parent` jej proces, a `args` to jej argumenty."""
        self.store, self.app, self.folder = store, app, places.support / "aktualizacja"
        self.new = self.folder / "nowa.app"
        self._working, self._port, self._args, self._parent, self._latest = working, port, args, parent, latest
        self._fetch, self._clock, self._swap = fetch, clock, swap
        self._note, self._checked, self._next_check, self._not_before, self._touched = "", None, 0, 0, clock()
        self._asked, self._now, self._swapping, self._ready, self._news = False, False, None, None, None
        self._wake, self._stopping = threading.Event(), threading.Event()
        self._settle()

    # --- ekran ---------------------------------------------------------------------------------------------------

    def view(self):
        ready = self._ready or {}
        return {"version": VERSION, "can": bool(self.app), "ready": ready.get("version"), "changes": ready.get("changes", []), "note": self._note,
                "checked": self._checked, "news": self._news, "history": changes.history()}

    def touched(self):
        """Ktoś właśnie czegoś używa, więc to zła chwila na ponowne uruchomienie."""
        self._touched = self._clock()

    def ask(self):
        """Sprawdź od razu. Wersja, która kiedyś nie wstała, dostaje wtedy drugą szansę."""
        if self.app:
            self._asked, self._note = True, "Sprawdzam."
            self._wake.set()

    def install(self):
        """Zainstaluj bez czekania na spokojną chwilę."""
        if self._ready:
            self._now, self._not_before = True, 0
            self._note = "Zainstaluje się, gdy program skończy to, co teraz robi." if self._working() else "Program zaraz uruchomi się ponownie."
            self._wake.set()

    def seen(self):
        self._news = None
        self._result.unlink(missing_ok=True)

    # --- praca w tle ---------------------------------------------------------------------------------------------

    def tick(self):
        if not self.app:
            return
        self._read_result()
        if self._swapping:
            if self._swapping.poll() is None:
                return
            self._swapping, self._now, self._not_before = None, False, self._clock() + AGAIN
            self._note = "Program nie dał się zamknąć do aktualizacji. Spróbuję później."
        if self._ready and not self._asked:
            if self._good_moment():
                self._begin()
        elif self._asked or self._clock() >= self._next_check:
            self._look()

    def _good_moment(self):
        now = self._clock()
        return not self._working() and now >= self._not_before and (self._now or now - self._touched >= CALM)

    def _begin(self):
        script = self.folder / SWAP.name  # kopia, bo oryginał zniknie razem ze starą wersją
        shutil.copyfile(SWAP, script)
        self._note = "Program uruchamia się ponownie."
        self._swapping = self._swap(["/bin/sh", script, self.app, self.new, str(self._parent), str(self._port), self._ready["version"], self.folder, *self._args])

    def _look(self):
        asked, self._asked = self._asked, False
        self._next_check = self._clock() + AGAIN
        if not os.access(self.app.parent, os.W_OK) or "/AppTranslocation/" in str(self.app):
            self._note = "Przenieś program do folderu Aplikacje, wtedy będzie się sam aktualizował."
            return
        try:
            with self._fetch(self._latest) as answer:
                release = json.load(answer)
            version = release["tag_name"].removeprefix("v")
            wanted = changes.newer(version, VERSION) and (asked or version not in self._refused())
            if wanted and (self._ready or {}).get("version") != version:
                self._download(release, version)
            self._note, self._checked, self._next_check = "", self._clock(), self._clock() + EVERY
        except BadPackage as error:
            self._note = f"Pobrana paczka jest zła: {error}. Spróbuję później."
        except (OSError, ValueError, KeyError):
            self._note = "Nie udało się sprawdzić, czy jest nowa wersja. Sprawdź internet." if not self._note.startswith("Za mało") else self._note
        finally:
            if not self._ready:
                self._tidy()

    def _download(self, release, version):
        self.folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.folder).free < ROOM:
            self._note = "Za mało miejsca na dysku Maca, żeby pobrać nową wersję. Potrzebny jest 1 GB."
            raise OSError(self._note)
        self._forget()
        links = {asset["name"]: asset["browser_download_url"] for asset in release["assets"]}
        if not {PACKAGE, f"{PACKAGE}.sha256"} <= links.keys():
            raise BadPackage("brakuje w niej plików")
        with self._fetch(links[f"{PACKAGE}.sha256"]) as answer:
            wanted = answer.read(1000).decode(errors="replace").split()[:1]
        package, unpacked, digest, done = self.folder / PACKAGE, self.folder / "rozpakowana", hashlib.sha256(), 0
        with self._fetch(links[PACKAGE]) as answer, open(package, "wb") as out:
            size = int(answer.headers.get("Content-Length") or 0)
            while portion := answer.read(PORTION):
                if self._stopping.is_set():
                    raise OSError("program się zamyka")
                out.write(portion)
                digest.update(portion)
                done += len(portion)
                self._note = f"Pobieram wersję {version}" + (f", {round(100 * done / size)}%." if size else ".")
        if wanted != [digest.hexdigest()]:
            raise BadPackage("suma kontrolna się nie zgadza")
        subprocess.run(["ditto", "-x", "-k", package, unpacked], capture_output=True)
        found = [*unpacked.glob("*.app")]
        if len(found) != 1:
            raise BadPackage("nie ma w niej aplikacji")
        check_app(found[0], version)
        found[0].rename(self.new)
        self._ready = {"version": version, "changes": changes.points(release.get("body") or "")}
        (self.folder / "gotowa.json").write_text(json.dumps(self._ready, ensure_ascii=False), encoding="utf-8")
        shutil.rmtree(unpacked, ignore_errors=True)
        package.unlink()

    # --- pamięć między uruchomieniami ----------------------------------------------------------------------------

    @property
    def _result(self):
        return self.folder / "wynik.txt"

    @property
    def _before(self):
        return self.folder / "poprzednia.app"

    def _settle(self):
        """Porządek po starcie: czy podmiana się udała i czy coś czeka na instalację."""
        self._read_result()
        try:
            ready = json.loads((self.folder / "gotowa.json").read_text(encoding="utf-8"))
            if self.new.is_dir() and changes.newer(ready["version"], VERSION) and ready["version"] not in self._refused():
                self._ready = ready
        except (OSError, ValueError, KeyError):
            pass
        if not self._ready:
            self._tidy()

    def _read_result(self):
        """Skrypt pisze „dobra” dopiero wtedy, gdy nowa wersja już działa, więc trzeba tu zaglądać także po starcie."""
        try:
            how, version, why = (*self._result.read_text(encoding="utf-8").strip().split(" ", 2), "")[:3]
        except (OSError, ValueError):
            how = version = why = ""
        if how == "dobra" and self._news is None:
            self._news = version
            shutil.rmtree(self._before, ignore_errors=True)
        elif how == "zla":
            self.store.log("Aktualizacja", f"Wersja {version} nie uruchomiła się, więc wróciła poprzednia.", why=why, todo="Nic nie musisz robić. Program poczeka na następną wersję.")
            with open(self.folder / "odrzucone.txt", "a", encoding="utf-8") as out:
                out.write(f"{version}\n")
            self._result.unlink()

    def _refused(self):
        try:
            return (self.folder / "odrzucone.txt").read_text(encoding="utf-8").split()
        except OSError:
            return []

    def _forget(self):
        self._ready = None
        self._tidy()

    def _tidy(self):
        """Usuwa z własnego folderu wszystko poza wynikiem ostatniej podmiany i listą wersji, które nie wstały."""
        for left in self.folder.iterdir() if self.folder.is_dir() else ():
            if left.name in (self._result.name, "odrzucone.txt", self._before.name):
                continue
            shutil.rmtree(left, ignore_errors=True) if left.is_dir() else left.unlink(missing_ok=True)

    # --- wątek ---------------------------------------------------------------------------------------------------

    def start(self):
        threading.Thread(target=self._loop, name="Aktualizacja", daemon=True).start()

    def stop(self):
        self._stopping.set()
        self._wake.set()

    def _loop(self):
        while not self._stopping.is_set():
            self._wake.clear()
            try:
                self.tick()
            except Exception:
                self._next_check = self._not_before = self._clock() + AGAIN
                self.store.log("Aktualizacja", "Nieoczekiwany błąd przy aktualizacji.", todo="Program spróbuje później.", details=traceback.format_exc())
            self._wake.wait(5 if self._ready or self._swapping or self._before.exists() else 30)
