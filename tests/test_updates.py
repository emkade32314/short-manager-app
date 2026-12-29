import hashlib
import io
import json
import plistlib
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from shortmanager import VERSION, updates
from shortmanager.updates import Updates

NEW = "9.0.1"


def make_app(folder, version=NEW, identifier=updates.IDENTIFIER, sign=True, name="Short Manager 1.app"):
    app = folder / name
    (app / "Contents/MacOS").mkdir(parents=True)
    shutil.copy("/usr/bin/true", app / "Contents/MacOS/Program")
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Program", "CFBundleIdentifier": identifier,
                                                             "CFBundleShortVersionString": version, "CFBundlePackageType": "APPL"}))
    if sign:
        subprocess.run(["codesign", "-f", "-s", "-", f'-r=designated => identifier "{identifier}"', app], check=True, capture_output=True)
    return app


def pack(app):
    file = app.parent / "paczka.zip"
    subprocess.run(["ditto", "-c", "-k", "--keepParent", app, file], check=True)
    return file.read_bytes()


class World:
    def __init__(self, places, store, tmp_path):
        self.now, self.is_working, self.asked, self.swapped, self.offline = 1000.0, False, [], [], False
        self.app = make_app(tmp_path / "Aplikacje", VERSION)
        self.places, self.store = places, store
        self.publish(pack(make_app(tmp_path / "nowa")))
        self.start()

    def start(self, app=...):
        self.updates = Updates(self.places, self.store, self.app if app is ... else app, working=lambda: self.is_working, port=8770, args=["--port", "8770"], parent=77,
                               fetch=self.fetch, clock=lambda: self.now, swap=self.swap)

    def publish(self, package, version=NEW, digest=None, body="- Nowość\n- Poprawka"):
        assets = {updates.PACKAGE: package, updates.PACKAGE + ".sha256": f"{digest or hashlib.sha256(package).hexdigest()}  {updates.PACKAGE}\n".encode()}
        self.files = {f"https://pliki/{name}": content for name, content in assets.items()}
        self.files[updates.LATEST] = json.dumps({"tag_name": f"v{version}", "body": body,
                                                 "assets": [{"name": name, "browser_download_url": f"https://pliki/{name}"} for name in assets]}).encode()

    def fetch(self, url):
        self.asked.append(url)
        if self.offline:
            raise OSError("nie ma sieci")
        answer = io.BytesIO(self.files[url])
        answer.headers = {"Content-Length": str(len(self.files[url]))}
        return answer

    def swap(self, command):
        self.swapped.append([str(part) for part in command])
        return SimpleNamespace(poll=lambda: None)

    @property
    def view(self):
        return self.updates.view()

    @property
    def left(self):
        return sorted(p.name for p in self.updates.folder.iterdir()) if self.updates.folder.exists() else []


@pytest.fixture
def w(places, store, tmp_path):
    return World(places, store, tmp_path)


def test_new_version_is_downloaded_checked_and_described(w):
    w.updates.tick()
    assert w.view["ready"] == NEW and w.view["changes"] == ["Nowość", "Poprawka"] and w.view["checked"] == 1000
    assert (w.updates.new / "Contents/MacOS/Program").exists() and not w.swapped
    w.start()  # po restarcie paczka dalej czeka i nie jest pobierana drugi raz
    w.asked.clear()
    w.updates.tick()
    assert w.view["ready"] == NEW and not w.asked


@pytest.mark.parametrize("version", [VERSION, "0.9.9", "1.1.0-beta"])
def test_same_older_and_trial_versions_are_left_alone(w, version):
    w.publish(b"cokolwiek", version)
    w.updates.tick()
    assert w.view["ready"] is None and w.asked == [updates.LATEST] and w.view["note"] == ""


def test_asks_again_only_after_hours_or_when_told(w):
    w.publish(b"", VERSION)
    for later in (0, 60, updates.EVERY - 1):
        w.now = 1000 + later
        w.updates.tick()
    assert len(w.asked) == 1
    w.updates.ask()
    w.updates.tick()
    w.now += updates.EVERY
    w.updates.tick()
    assert len(w.asked) == 3


def broken_package(w, tmp_path, how):
    good = w.files[f"https://pliki/{updates.PACKAGE}"]
    if how == "zła suma":
        w.publish(good, digest="0" * 64)
    elif how == "zerwane":
        w.publish(good)
        w.files[f"https://pliki/{updates.PACKAGE}"] = good[:len(good) // 2]
    elif how == "obca aplikacja":
        w.publish(pack(make_app(tmp_path / "zla", identifier="com.obcy.program")))
    elif how == "inna wersja w środku":
        w.publish(pack(make_app(tmp_path / "zla", version="9.0.0")))
    elif how == "zepsuty podpis":
        app = make_app(tmp_path / "zla")
        (app / "Contents/Info.plist").write_bytes((app / "Contents/Info.plist").read_bytes() + b"\n")
        w.publish(pack(app))
    elif how == "nie ma podpisu":
        w.publish(pack(make_app(tmp_path / "zla", sign=False)))
    elif how == "nie zip":
        w.publish(b"<html>blad</html>")
    elif how == "bez plików":
        w.files[updates.LATEST] = json.dumps({"tag_name": f"v{NEW}", "body": "", "assets": []}).encode()


@pytest.mark.parametrize("how", ["zła suma", "zerwane", "obca aplikacja", "inna wersja w środku", "zepsuty podpis", "nie ma podpisu", "nie zip", "bez plików"])
def test_bad_package_is_never_installed(w, tmp_path, how):
    broken_package(w, tmp_path, how)
    w.updates.tick()
    w.updates.install()
    w.now += 7200
    w.updates.tick()
    assert w.view["ready"] is None and not w.swapped and w.left == [] and "1.0" not in w.view["note"] and w.view["note"]


def test_no_internet_is_not_an_error_in_the_journal(w):
    w.offline = True
    w.updates.tick()
    assert "internet" in w.view["note"] and not w.store.journal() and w.left == []
    w.offline, w.now = False, w.now + updates.AGAIN
    w.updates.tick()
    assert w.view["ready"] == NEW and w.view["note"] == ""


def test_too_little_room(w, monkeypatch):
    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(free=2e8))
    w.updates.tick()
    assert w.view["ready"] is None and "miejsca" in w.view["note"] and w.asked == [updates.LATEST]


def test_app_in_a_read_only_place_says_where_to_move_it(w):
    w.app.parent.chmod(0o555)
    try:
        w.updates.tick()
        assert "Aplikacje" in w.view["note"] and not w.asked
    finally:
        w.app.parent.chmod(0o755)


def test_from_sources_there_are_no_updates(w):
    w.start(app=None)
    w.updates.tick()
    w.updates.ask()
    w.updates.tick()
    assert not w.view["can"] and not w.asked


def test_waits_for_work_and_for_ten_quiet_minutes(w):
    w.updates.tick()
    w.is_working, w.now = True, w.now + 5000
    w.updates.tick()
    assert not w.swapped
    w.is_working = False
    w.updates.touched()
    w.now += updates.CALM - 1
    w.updates.tick()
    assert not w.swapped
    w.now += 2
    w.updates.tick()
    command = w.swapped[0]
    assert command[0] == "/bin/sh" and command[2:] == [str(w.app), str(w.updates.new), "77", "8770", NEW, str(w.updates.folder), "--port", "8770"]
    w.updates.tick()
    assert len(w.swapped) == 1  # podmiana już trwa


def test_install_now_waits_only_for_work(w):
    w.updates.tick()
    w.is_working = True
    w.updates.install()
    w.updates.tick()
    assert not w.swapped and "skończy" in w.view["note"]
    w.is_working = False
    w.updates.tick()
    assert len(w.swapped) == 1


def test_when_the_app_does_not_close_it_tries_again_later(w):
    w.swap = lambda command: w.swapped.append(command) or SimpleNamespace(poll=lambda: 1)
    w.start()
    w.updates.tick()
    w.updates.install()
    w.updates.tick()
    w.updates.tick()
    assert len(w.swapped) == 1 and w.view["ready"] == NEW and w.view["note"]
    w.now += updates.AGAIN + 1
    w.updates.tick()
    assert len(w.swapped) == 2


def test_after_a_good_update_the_news_waits_to_be_read(w, monkeypatch):
    w.updates.tick()
    (w.updates.folder / "wynik.txt").write_text(f"dobra {NEW}\n")
    monkeypatch.setattr(updates, "VERSION", NEW)
    for _ in range(2):
        w.start()
        assert w.view["news"] == NEW and w.view["ready"] is None and w.left == ["wynik.txt"]
    w.updates.seen()
    assert w.view["news"] is None and w.left == []
    w.start()
    assert w.view["news"] is None and not w.store.journal()


def test_result_that_comes_after_the_start_is_noticed(w, monkeypatch):
    monkeypatch.setattr(updates, "VERSION", NEW)
    (w.updates.folder / "poprzednia.app").mkdir(parents=True)  # skrypt jeszcze czeka, czy nowa wersja odpowie
    w.start()
    w.updates.tick()
    assert w.view["news"] is None and w.left == ["poprzednia.app"]
    (w.updates.folder / "wynik.txt").write_text(f"dobra {NEW}\n")
    w.updates.tick()
    assert w.view["news"] == NEW and w.left == ["wynik.txt"]


def test_version_that_did_not_start_is_not_tried_again(w):
    w.updates.tick()
    (w.updates.folder / "wynik.txt").write_text(f"zla {NEW} Nowa wersja nie odpowiedziała.\n")
    w.start()
    entry = w.store.journal()[0]
    assert NEW in entry["what"] and entry["why"] == "Nowa wersja nie odpowiedziała." and w.view["ready"] is None
    w.now += updates.EVERY
    w.updates.tick()
    assert w.view["ready"] is None and w.asked[-1] == updates.LATEST and len(w.store.journal()) == 1
    w.publish(w.files[f"https://pliki/{updates.PACKAGE}"], "9.0.2")
    w.now += updates.EVERY
    w.updates.tick()
    assert w.asked[-1] != updates.LATEST  # następna wersja dostaje swoją szansę


def test_manual_check_forgives_a_version_that_did_not_start(w):
    (w.updates.folder).mkdir(parents=True, exist_ok=True)
    (w.updates.folder / "wynik.txt").write_text(f"zla {NEW} powód\n")
    w.start()
    w.updates.ask()
    w.updates.tick()
    assert w.view["ready"] == NEW
