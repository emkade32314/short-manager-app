"""Start programu: skąd wie, gdzie leży, i kiedy kończy się razem z aplikacją."""
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from shortmanager import places, youtube

PROGRAM = Path(__file__).resolve().parent.parent


def test_program_knows_the_app_it_lives_in():
    assert places.bundle("/Applications/Short Manager 1.app/Contents/Resources/program/shortmanager/places.py") == Path("/Applications/Short Manager 1.app")
    assert places.bundle("/Users/ktos/program/shortmanager/places.py") is None and places.bundle() is None


def test_first_folder_for_films_is_never_inside_the_app(monkeypatch):
    assert places.first_work_folder() == PROGRAM.parent / "dane"
    monkeypatch.setattr(places, "bundle", lambda: Path("/Applications/Short Manager 1.app"))
    assert places.first_work_folder() == Path.home() / "Movies/Short Manager"


def test_own_node_goes_first(tmp_path, monkeypatch):
    monkeypatch.setattr(places, "TOOLS", tmp_path)
    assert youtube.options()["js_runtimes"] == {"node": {}}
    (tmp_path / "node").write_text("")
    assert youtube.options()["js_runtimes"] == {"node": {"path": str(tmp_path / "node")}}


def test_after_an_update_the_app_gets_only_its_own_arguments():
    from shortmanager.__main__ import app_arguments
    assert app_arguments(["--no-browser", "--with-app", "--port", "8771", "--support", "/x y"]) == ["--port", "8771", "--support", "/x y"]


def answers(port):
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=1).status == 200
    except OSError:
        return False


def wait_until(check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_program_ends_together_with_the_app(tmp_path):
    support = tmp_path / "wsparcie"
    support.mkdir()
    (support / "ustawienia.json").write_text(json.dumps({"gemini_keys": [], "notify_targets": [], "render_folder": str(tmp_path), "work_folder": str(tmp_path / "dane")}))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    # udawana aplikacja: uruchamia program i czeka
    app = subprocess.Popen([sys.executable, "-c", "import subprocess,sys; subprocess.run(sys.argv[1:])", sys.executable, "-m", "shortmanager",
                            "--port", str(port), "--no-browser", "--with-app", "--support", str(support)], cwd=PROGRAM, stdout=subprocess.DEVNULL)
    try:
        assert wait_until(lambda: answers(port)), "program nie wstał"
        second = subprocess.run([sys.executable, "-m", "shortmanager", "--port", str(port), "--no-browser", "--with-app", "--support", str(support)], cwd=PROGRAM, stdout=subprocess.DEVNULL)
        assert second.returncode == 3  # aplikacja wie, że port jest jeszcze zajęty
    finally:
        app.kill()  # nagła śmierć, bez pożegnania
        app.wait()
    assert wait_until(lambda: not answers(port)), "program został osierocony"
