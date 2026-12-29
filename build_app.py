"""Składa aplikację na Maca: okno w Swifcie, własny Python z bibliotekami, ffmpeg, Node i program.

    .venv/bin/python build_app.py [FOLDER]     domyślnie build/
"""
import compileall
import hashlib
import importlib.metadata
import json
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from py_compile import PycInvalidationMode

from packaging.requirements import Requirement

from shortmanager import VERSION
from shortmanager.__main__ import OLD_PROGRAM, SUPPORT
from shortmanager.updates import IDENTIFIER

ROOT = Path(__file__).resolve().parent
NAME = "Short Manager 1"  # pod samą nazwą „Short Manager” w Aplikacjach leży jeszcze stary program
TARGET = "arm64-apple-macos13.0"
LIBRARY = "lib/python3.12"
SPARE = ("include", "share", "lib/libpython*", "lib/pkgconfig", "lib/itcl*", "lib/libtcl*", "lib/tcl*", "lib/thread*", "lib/tk*", f"{LIBRARY}/config-*",
         *(f"{LIBRARY}/{name}" for name in ("test", "tkinter", "turtledemo", "turtle.py", "idlelib", "lib2to3", "ensurepip", "pydoc_data", "unittest", "site-packages",
                                             "lib-dynload/_tkinter*", "lib-dynload/_test*")))
WHY = {
    "NSRemovableVolumesUsageDescription": "Na tym dysku leżą filmy, pliki robocze i gotowe rolki.",
    "NSNetworkVolumesUsageDescription": "Na tym dysku sieciowym zapisują się gotowe rolki.",
    "NSDownloadsFolderUsageDescription": "Program zapisuje pliki w folderze, który wybierzesz.",
    "NSDocumentsFolderUsageDescription": "Program zapisuje pliki w folderze, który wybierzesz.",
    "NSDesktopFolderUsageDescription": "Program zapisuje pliki w folderze, który wybierzesz.",
    "NSLocalNetworkUsageDescription": "Telefon i drugi komputer łączą się z programem przez sieć domową.",
}


def _run(*command):
    done = subprocess.run([*map(str, command)], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise SystemExit(f"Nie wyszło: {' '.join(map(str, command))}\n{done.stderr}")
    return done.stdout


def _cached(sources, name, make):
    """Wynik kompilacji z build/cache, dopóki źródła są te same."""
    mark = hashlib.sha256(b"".join(Path(s).read_bytes() for s in sources) + TARGET.encode()).hexdigest()[:16]
    ready = ROOT / "build/cache" / f"{name}-{mark}"
    if not ready.exists():
        ready.parent.mkdir(parents=True, exist_ok=True)
        part = ready.with_name(f"nowy-{ready.name}")
        make(part)
        part.rename(ready)
    return ready


def _swift(source):
    return _cached([ROOT / source], Path(source).stem, lambda out: _run("swiftc", "-O", "-target", TARGET, "-o", out, source))


def _icon():
    def make(out):
        pictures, picture = out.with_suffix(".iconset"), out.with_suffix(".icns")
        _run(_swift("mac/icon.swift"), pictures)
        _run("iconutil", "-c", "icns", "-o", picture, pictures)
        shutil.rmtree(pictures)
        picture.rename(out)
    return _cached([ROOT / "mac/icon.swift"], "ikona", make)


def _node():
    """Node z tego Maca, tylko dla Apple Silicon i bez symboli."""
    source = Path(shutil.which("node") or "/usr/local/bin/node").resolve()

    def make(out):
        if len(_run("lipo", "-archs", source).split()) > 1:
            _run("lipo", source, "-thin", "arm64", "-output", out)
        else:
            shutil.copy(source, out)
        subprocess.run(["strip", "-x", out], capture_output=True)
        _run("codesign", "-f", "-s", "-", out)
    return _cached([source], "node", make)


def libraries(name="yt-dlp[default]"):
    """Biblioteki potrzebne programowi, razem z tym, czego potrzebują one same."""
    found, waiting = {}, [Requirement(name)]
    while waiting:
        wanted = waiting.pop()
        library = importlib.metadata.distribution(wanted.name)
        known = found.setdefault(library.name, (library, set()))
        extras = {"", *wanted.extras} - known[1]
        known[1].update(extras)
        for line in library.requires or [] if extras else []:
            needed = Requirement(line)
            if not needed.marker or any(needed.marker.evaluate({"extra": extra}) for extra in extras):
                waiting.append(needed)
    return [library for library, _ in found.values()]


def _python(place):
    shutil.copytree(sys.base_prefix, place, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
    for spare in SPARE:
        for left in place.glob(spare):
            shutil.rmtree(left) if left.is_dir() else left.unlink()
    for program in (place / "bin").iterdir():
        if program.name != "python3.12":
            program.unlink()
    packages = place / LIBRARY / "site-packages"
    packages.mkdir()
    for library in libraries():
        for file in library.files:
            if ".." in file.parts or "__pycache__" in file.parts:
                continue
            (packages / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(file.locate(), packages / file)
    (packages / "program.pth").write_text("../../../../program\n")
    for file in (place / LIBRARY).glob("_sysconfigdata*.py"):  # zostaje w nim folder, w którym Python był instalowany
        file.write_text(file.read_text().replace(sys.base_prefix, "/python"))


def _program(place):
    listed = _run("git", "ls-files", "--cached", "--others", "--exclude-standard", "shortmanager").splitlines()
    for name in (*listed, "CHANGELOG.md"):
        if (ROOT / name).exists():
            (place / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, place / name)
    (place / "bin").mkdir()
    shutil.copy(ROOT / "bin/ffmpeg", place / "bin/ffmpeg")
    shutil.copy(_node(), place / "bin/node")
    shutil.copy(_swift("helper/main.swift"), place / "bin/helper")


def build(folder, version=VERSION):
    """Gotowa, podpisana aplikacja w podanym folderze."""
    app = Path(folder).resolve() / f"{NAME}.app"
    shutil.rmtree(app, ignore_errors=True)
    inside = app / "Contents"
    (inside / "MacOS").mkdir(parents=True)
    (inside / "Resources").mkdir()
    shutil.copy(_swift("mac/main.swift"), inside / "MacOS/Short Manager")
    shutil.copy(_icon(), inside / "Resources/ikona.icns")
    (inside / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "Short Manager", "CFBundleDisplayName": NAME, "CFBundleExecutable": "Short Manager", "CFBundleIdentifier": IDENTIFIER, "CFBundleIconFile": "ikona.icns",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": version, "CFBundleVersion": version, "CFBundleDevelopmentRegion": "pl",
        "LSMinimumSystemVersion": "13.0", "NSHighResolutionCapable": True, "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}, **WHY}))
    _python(inside / "Resources/python")
    _program(inside / "Resources/program")
    compileall.compile_dir(inside / "Resources", quiet=2, stripdir=str(inside / "Resources"), workers=4, invalidation_mode=PycInvalidationMode.UNCHECKED_HASH)
    _run("xattr", "-cr", app)
    _run("codesign", "-f", "-s", "-", f'-r=designated => identifier "{IDENTIFIER}"', app)
    return app


# --- kontrola, czy nie ma w środku nic prywatnego -----------------------------------------------------------------

PRIVATE_FILES = re.compile(r"ustawienia.*\.json|config\.json|projects\.json|CLAUDE\.md|.*\.(db|db-\w+|mogrt|aep|docx|mp4|mov|wav|jpe?g|heic|log)", re.I)
EMAIL = re.compile(rb"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.I)


def own_secrets():
    """Klucze i tokeny z ustawień obu programów na tym Macu, żeby sprawdzić, że żadnego nie ma w paczce."""
    found = {}

    def collect(name, value):
        for key, inner in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
            collect(f"{name}.{key}", inner)
        if isinstance(value, str) and len(value) >= 8 and re.search("key|token|secret|topic|bark|notify", name, re.I):
            found[name] = value
    for file in (SUPPORT / "ustawienia.json", OLD_PROGRAM / "config.json"):
        if file.exists():
            collect(file.stem, json.loads(file.read_text(encoding="utf-8")))
    return found


def own_words():
    """Ścieżki, po których można poznać tego Maca."""
    folder = ROOT.parts[:3] if ROOT.parts[1] == "Volumes" else ()
    return [str(Path.home()), *([str(Path(*folder))] if folder else [])]


def leaks(app, secrets=None, words=None):
    """Co w paczce nie powinno się znaleźć. Wartości kluczy nigdy nie wypisuje."""
    secrets, words = own_secrets() if secrets is None else secrets, own_words() if words is None else words
    found = []
    for file in sorted(p for p in Path(app).rglob("*") if p.is_file() and not p.is_symlink()):
        name, content = file.relative_to(app), file.read_bytes()
        if PRIVATE_FILES.fullmatch(file.name):
            found.append(f"{name}: taki plik nie może być w paczce")
        elif hit := next((label for label, value in secrets.items() if value.encode() in content), None):
            found.append(f"{name}: jest w nim {hit}")
        elif any(word.encode() in content for word in words):
            found.append(f"{name}: jest w nim prywatna ścieżka")
        elif "program" in name.parts and "bin" not in name.parts and EMAIL.search(content):
            found.append(f"{name}: jest w nim adres e-mail")
    return found


if __name__ == "__main__":
    ready = build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build")
    problems = leaks(ready)
    print("\n".join(problems) or f"Gotowe: {ready}")
    sys.exit(bool(problems))
