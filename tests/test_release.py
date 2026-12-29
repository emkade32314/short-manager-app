"""Wydawanie na udawanym GitHubie: kolejność kroków i to, co ma wydanie zatrzymać."""
import hashlib
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import release  # noqa: E402
from shortmanager import updates  # noqa: E402

TOKEN = "ghp_" + "UdawanyTokenDoTestu"
CHANGES = "# Lista zmian\n\n## 1.0.1 (2027-01-02)\n\n- Nowość\n- Poprawka\n\n## 1.0.0 (2026-12-30)\n\n- Początek\n"


class FakeGitHub(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Answers)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.steps, self.tags, self.release, self.assets, self.fail_on = [], {"v1.0.0"}, None, {}, None
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Answers(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _reply(self, code, content):
        content = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.send_response(code)
        self.send_header("Content-Length", len(content))
        self.end_headers()
        self.wfile.write(content)

    def _any(self):
        github, body = self.server, self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path, _, query = self.path.partition("?")
        if path.startswith("/pliki/"):
            return self._reply(200, github.assets[path.removeprefix("/pliki/")])
        if self.command != "GET":
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                return self._reply(401, {})
            step = f"{self.command} {query.removeprefix('name=') or path.removeprefix('/repos/emkade32314/short-manager-app/')}"
            github.steps.append(step)
            if github.fail_on and github.fail_on in step:
                return self._reply(500, {"message": "awaria"})
        if path.endswith("/releases/latest"):
            ready = github.release and not github.release["draft"]
            return self._reply(200, {**github.release, "assets": [{"name": n, "browser_download_url": f"{github.url}/pliki/{n}"} for n in github.assets]}) if ready else self._reply(404, {})
        if "/git/ref/tags/" in path:
            return self._reply(200 if path.rpartition("/")[2] in github.tags else 404, {})
        if self.command == "POST" and path.endswith("/releases"):
            github.release = json.loads(body)
            return self._reply(201, {"id": 7, "upload_url": f"{github.url}/wgraj{{?name,label}}"})
        if self.command == "POST":
            github.assets[query.removeprefix("name=")] = body
            return self._reply(201, {})
        if self.command == "PATCH":
            github.release |= json.loads(body)
            return self._reply(200, github.release)
        github.release = None
        self._reply(204, b"")

    do_GET = do_POST = do_PATCH = do_DELETE = _any


@pytest.fixture
def github():
    server = FakeGitHub()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def repo(tmp_path):
    """Czyste repozytorium na gałęzi main, takie samo jak zdalne."""
    far, near = tmp_path / "zdalne.git", tmp_path / "program"
    git = lambda *command: subprocess.run(["git", *map(str, command)], check=True, capture_output=True, text=True, cwd=near if near.exists() else tmp_path)
    git("init", "-q", "--bare", "-b", "main", far)
    git("clone", "-q", far, near)
    (near / "CHANGELOG.md").write_text(CHANGES)
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "start")
    git("push", "-q", "origin", "HEAD:main")
    return near


@pytest.fixture
def files(tmp_path):
    package = tmp_path / updates.PACKAGE
    package.write_bytes(b"paczka")
    digest = tmp_path / f"{updates.PACKAGE}.sha256"
    digest.write_text(f"{hashlib.sha256(b'paczka').hexdigest()}  {updates.PACKAGE}\n")
    return [package, digest]


def test_release_is_public_only_after_both_files_are_there(github, files):
    release.publish("1.0.1", ["Nowość", "Poprawka"], "abc123", files, TOKEN, api=github.url)
    assert github.steps == ["POST releases", f"POST {updates.PACKAGE}", f"POST {updates.PACKAGE}.sha256", "PATCH releases/7"]
    assert github.release["tag_name"] == "v1.0.1" and github.release["target_commitish"] == "abc123" and github.release["draft"] is False
    assert github.release["body"] == "- Nowość\n- Poprawka" and github.assets[updates.PACKAGE] == b"paczka"


@pytest.mark.parametrize("where", [f"POST {updates.PACKAGE}", "sha256", "PATCH"])
def test_failed_release_leaves_nothing_behind(github, files, where):
    github.fail_on = where
    with pytest.raises(SystemExit) as stopped:
        release.publish("1.0.1", ["Nowość"], "abc123", files, TOKEN, api=github.url)
    assert github.release is None and github.steps[-1] == "DELETE releases/7" and TOKEN not in str(stopped.value)


def test_wrong_token_is_a_plain_sentence(github, files):
    with pytest.raises(SystemExit, match="GitHub odmówił") as stopped:
        release.publish("1.0.1", ["Nowość"], "abc123", files, "zly-token", api=github.url)
    assert "zly-token" not in str(stopped.value) and github.release is None


def test_what_is_public_is_checked_like_the_app_does_it(github, files):
    release.publish("1.0.1", ["Nowość"], "abc123", files, TOKEN, api=github.url)
    release.check_public("1.0.1", files[0], api=github.url)
    github.assets[updates.PACKAGE] = b"inna"
    with pytest.raises(SystemExit, match="inna wersja niż"):
        release.check_public("1.0.1", files[0], api=github.url)


def test_clean_and_sent_repository_can_be_released(github, repo):
    assert release.obstacles("1.0.1", repo, api=github.url) == []


@pytest.mark.parametrize("spoil, why", [
    (lambda git, repo: (repo / "CHANGELOG.md").write_text(CHANGES + "\n"), "niezapisane"),
    (lambda git, repo: (repo / "nowy.py").write_text(""), "niezapisane"),
    (lambda git, repo: git("switch", "-qc", "inna"), "main"),
    (lambda git, repo: git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x"), "wysłany"),
])
def test_unfinished_work_blocks_release(github, repo, spoil, why):
    spoil(lambda *command: subprocess.run(["git", *command], check=True, capture_output=True, cwd=repo), repo)
    found = release.obstacles("1.0.1", repo, api=github.url)
    assert len(found) == 1 and why in found[0]


def test_used_number_and_missing_changes_block_release(github, repo):
    assert "już jest" in release.obstacles("1.0.0", repo, api=github.url)[0]
    assert "liście zmian" in release.obstacles("1.0.2", repo, api=github.url)[0]


def test_leak_stops_before_packing(tmp_path, monkeypatch):
    monkeypatch.setattr(release.build_app, "build", lambda folder: tmp_path / "A.app")
    monkeypatch.setattr(release.build_app, "leaks", lambda app: ["kod.py: jest w nim klucz"])
    with pytest.raises(SystemExit, match="kod.py"):
        release.prepare(tmp_path)
    assert [*tmp_path.glob("*.zip")] == []


def test_token_comes_only_from_askpass(tmp_path, monkeypatch):
    ask = tmp_path / "haslo.sh"
    ask.write_text(f"#!/bin/sh\necho {TOKEN}\n")
    ask.chmod(0o755)
    monkeypatch.setenv("GIT_ASKPASS", str(ask))
    assert release.token() == TOKEN
    monkeypatch.delenv("GIT_ASKPASS")
    with pytest.raises(SystemExit, match="GIT_ASKPASS"):
        release.token()
