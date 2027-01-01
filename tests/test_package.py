"""Prawdziwa zbudowana aplikacja: podpis, działanie bez niczego z systemu i czy nie ma w niej nic prywatnego."""
import json
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_app  # noqa: E402
from shortmanager import VERSION, updates  # noqa: E402


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    return build_app.build(tmp_path_factory.mktemp("aplikacja"))


def alone(*command, **more):
    """Uruchamia tak, jak robi to ikona: bez PATH i bez zmiennych z terminala."""
    return subprocess.run(["env", "-i", *map(str, command)], capture_output=True, text=True, cwd="/", **more)


def test_app_passes_the_same_check_as_a_downloaded_one(app):
    assert app.name == "Short Manager 1.app"
    updates.check_app(app, VERSION)
    facts = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    assert facts["CFBundleName"] == "Short Manager" and facts["NSRemovableVolumesUsageDescription"] and (app / "Contents/Resources" / facts["CFBundleIconFile"]).exists()
    demand = subprocess.run(["codesign", "-d", "-r-", app], capture_output=True, text=True).stdout
    assert demand.strip() == f'designated => identifier "{updates.IDENTIFIER}"'  # dzięki temu zgody systemu przechodzą na następną wersję


def test_copy_in_the_menu_copies_text(app):
    """Samo `copy` klonuje obiekt, a okna ze stroną sklonować się nie da, więc Cmd+C zamykało program."""
    listed = subprocess.run(["otool", "-v", "-s", "__TEXT", "__objc_methname", app / "Contents/MacOS/Short Manager"], capture_output=True, text=True, check=True).stdout
    names = {line.split()[-1] for line in listed.splitlines() if line.strip()}
    assert {"cut:", "copy:", "paste:", "selectAll:"} <= names and "copy" not in names


def test_tools_inside_work_on_their_own(app):
    inside = app / "Contents/Resources"
    script = ("import json, sys, shortmanager.__main__, yt_dlp, Cryptodome, yt_dlp_ejs; from shortmanager import places, media, youtube, changes; "
              "from yt_dlp.utils._jsruntime import NodeJsRuntime as N; node = youtube.options()['js_runtimes']['node']['path']; "
              "print(json.dumps([str(places.bundle()), node, N(node).info.supported, media.FFMPEG, changes.history()[0]['version'], sys.path]))")
    done = alone(inside / "python/bin/python3.12", "-I", "-B", "-c", script)
    assert done.returncode == 0, done.stderr
    bundle, node, supported, ffmpeg, version, path = json.loads(done.stdout)
    assert bundle == str(app) and supported and version == VERSION and all(p.startswith(str(app)) for p in (node, ffmpeg, *path) if p)
    assert "7.1" in alone(ffmpeg, "-version").stdout and json.loads(alone(inside / "program/bin/helper", "font", "Helvetica").stdout) == {"found": True}
    updates.check_app(app, VERSION)  # uruchomienie niczego w środku nie zmieniło


def test_nothing_private_inside(app):
    assert build_app.leaks(app) == []


def test_only_what_is_needed(app):
    inside = app / "Contents/Resources"
    for spare in ("python/lib/python3.12/test", "python/lib/python3.12/tkinter", "python/lib/python3.12/site-packages/pytest", "python/lib/python3.12/site-packages/pip", "program/tests", "python/bin/pip"):
        assert not (inside / spare).exists(), spare
    assert sum(f.stat().st_size for f in app.rglob("*") if f.is_file() and not f.is_symlink()) < 260e6


SECRET = "AIza" + "TajnyKluczDoTestuPaczki"


@pytest.mark.parametrize("name, content", [
    ("ustawienia.json", b"{}"), ("stan.db", b""), ("NOWY PATEC.mogrt", b""), ("wytyczne.docx", b""), ("twarz.jpg", b""), ("film.mp4", b""), ("CLAUDE.md", b""),
    ("kod.py", f'KEY = "{SECRET}"'.encode()), ("program.bin", b"\0\1" + SECRET.encode() + b"\0"), ("log.txt", b"/Users/ktos/Movies"), ("opis.txt", b"pisz na ktos.tam@example.com"),
    ("dysk.pyc", b"\0/Volumes/Dysk Kogos/PROJEKTY\0")])
def test_private_things_are_found(tmp_path, name, content):
    inside = tmp_path / "A.app/Contents/Resources/program"
    inside.mkdir(parents=True)
    (inside / "dobry.py").write_text('VOLUMES = "/Volumes"  # zwykły kod')
    look = lambda: build_app.leaks(tmp_path / "A.app", secrets={"klucz": SECRET}, words=["/Users/ktos", "/Volumes/Dysk Kogos"])
    assert look() == []
    (inside / name).write_bytes(content)
    found = look()
    assert len(found) == 1 and name in found[0] and SECRET not in found[0]
