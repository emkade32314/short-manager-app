"""Podmiana aplikacji na małych udawanych aplikacjach, które naprawdę działają i odpowiadają na porcie."""
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from shortmanager.updates import SWAP

PROGRAM = '''#!/bin/sh
exec "{python}" "$(dirname "$0")/serwer.py" "$@"
'''
SERVER = '''import http.server, json, signal, sys
{prelude}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{"version": "{says}", "args": sys.argv[1:]}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.HTTPServer.allow_reuse_address = True
http.server.HTTPServer(("127.0.0.1", {port}), H).serve_forever()
'''
OPEN = '''#!/bin/sh
# udawane `open -g -a APLIKACJA --args …`
shift 2; app="$1"; shift 2
echo "$app $*" >> "{log}"
nohup "$app/Contents/MacOS/Program" "$@" >/dev/null 2>&1 &
'''


class World:
    def __init__(self, tmp_path):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.app = tmp_path / "Aplikacje/Short Manager (żółty) 1.app"
        self.new, self.folder, self.log = tmp_path / "wsparcie/nowa.app", tmp_path / "wsparcie", tmp_path / "otwarte.txt"
        self.folder.mkdir()
        tools = tmp_path / "narzedzia"
        tools.mkdir()
        (tools / "open").write_text(OPEN.format(log=self.log))
        (tools / "open").chmod(0o755)
        self.env = {**os.environ, "PATH": f"{tools}:/usr/bin:/bin:/usr/sbin:/sbin", "SM_START_LIMIT": "2", "SM_CLOSE_LIMIT": "2"}
        self.make(self.app, "1.0.0")

    def make(self, app, says, prelude=""):
        inside = app / "Contents/MacOS"
        inside.mkdir(parents=True)
        (inside / "Program").write_text(PROGRAM.format(python=sys.executable))
        (inside / "Program").chmod(0o755)
        (inside / "serwer.py").write_text(SERVER.format(prelude=prelude, says=says, port=self.port))
        (app / "wersja").write_text(says)

    def run(self, version="1.0.1"):
        self.old = subprocess.Popen([self.app / "Contents/MacOS/Program"])
        self.wait_for("1.0.0")
        script = subprocess.Popen(["/bin/sh", SWAP, self.app, self.new, str(self.old.pid), str(self.port), version, self.folder, "--port", str(self.port), "--support", "/x y"], env=self.env)
        while script.poll() is None:
            self.old.poll()  # w prawdziwym życiu proces sprząta system
            time.sleep(0.02)
        return script.returncode

    def answer(self):
        try:
            return urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/state", timeout=1).read().decode()
        except OSError:
            return ""

    def wait_for(self, version):
        end = time.time() + 8
        while f'"version": "{version}"' not in self.answer():
            assert time.time() < end, f"{version} nie odpowiada"
            time.sleep(0.02)

    @property
    def installed(self):
        return (self.app / "wersja").read_text()

    @property
    def result(self):
        file = self.folder / "wynik.txt"
        return file.read_text().strip() if file.exists() else ""

    def close(self):
        found = subprocess.run(["pgrep", "-f", str(self.app.parent.parent)], capture_output=True, text=True).stdout.split()
        for pid in found:
            if int(pid) != os.getpid():
                os.kill(int(pid), signal.SIGKILL)


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    yield world
    world.close()


def test_good_version_stays(w):
    w.make(w.new, "1.0.1")
    assert w.run() == 0
    assert w.installed == "1.0.1" and w.result == "dobra 1.0.1" and sorted(p.name for p in w.folder.iterdir()) == ["wynik.txt"]
    assert '"--after-update", "--port"' in w.answer() and '"/x y"' in w.answer()  # działa dalej z tymi samymi argumentami
    assert w.old.poll() is not None


@pytest.mark.parametrize("how", ["nie wstaje", "milczy", "inny numer"])
def test_bad_version_is_taken_back(w, how):
    w.make(w.new, "1.0.0" if how == "inny numer" else "1.0.1", {"nie wstaje": "sys.exit(1)", "milczy": "import time; time.sleep(60)"}.get(how, ""))
    (w.new / "wersja").write_text("zepsuta")
    assert w.run() == 0
    assert w.installed == "1.0.0" and w.result.startswith("zla 1.0.1 ") and [p.name for p in w.folder.iterdir()] == ["wynik.txt"]
    w.wait_for("1.0.0")
    assert len(w.log.read_text().splitlines()) == 2


def test_app_that_does_not_close_is_left_alone(w):
    (w.app / "Contents/MacOS/serwer.py").write_text((w.app / "Contents/MacOS/serwer.py").read_text().replace("class H", "signal.signal(signal.SIGTERM, signal.SIG_IGN)\nclass H", 1))
    w.make(w.new, "1.0.1")
    assert w.run() == 1
    assert w.installed == "1.0.0" and w.result == "" and w.new.exists() and '"version": "1.0.0"' in w.answer()


def test_when_the_mac_forbids_the_swap_the_old_one_runs_and_says_so(w):
    w.make(w.new, "1.0.1")
    w.app.parent.chmod(0o555)
    try:
        assert w.run() == 1
    finally:
        w.app.parent.chmod(0o755)
    w.wait_for("1.0.0")
    assert w.installed == "1.0.0" and w.result.startswith("zla 1.0.1 ")


def test_new_version_that_vanished_changes_nothing(w):
    assert w.run() == 1
    assert w.installed == "1.0.0" and '"version": "1.0.0"' in w.answer()
