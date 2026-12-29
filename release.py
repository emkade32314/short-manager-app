"""Składa wydanie i publikuje je na GitHubie.

    .venv/bin/python release.py              składa aplikację, sprawdza ją i pakuje do build/
    .venv/bin/python release.py --publish    to samo i jeszcze publikacja: szkic, dwa pliki, na końcu wydanie dla wszystkich

Token podaje program z GIT_ASKPASS, tak samo jak przy `git push`. Skrypt nigdzie go nie zapisuje i nie wypisuje.
"""
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import build_app
from shortmanager import VERSION, changes, updates

ROOT = Path(__file__).resolve().parent
API, _, REPOSITORY = updates.LATEST.removesuffix("/releases/latest").partition("/repos/")


def _call(method, url, token=None, content=None, kind="application/json"):
    headers = {"User-Agent": "ShortManager", "Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {token}"} if token else {}), **({"Content-Type": kind} if content else {})}
    with urllib.request.urlopen(urllib.request.Request(url, data=content, headers=headers, method=method), timeout=300) as answer:
        return answer.read()


def _git(repo, *command):
    return subprocess.run(["git", *command], capture_output=True, text=True, check=True, cwd=repo).stdout.strip()


def token():
    ask = os.environ.get("GIT_ASKPASS")
    if not ask:
        raise SystemExit("Brakuje tokenu. Ustaw GIT_ASKPASS na program, który go wypisze.")
    return subprocess.run([ask, "Password for GitHub"], capture_output=True, text=True, check=True).stdout.strip()


def whats_new(version, repo=ROOT):
    listed = changes.read((repo / "CHANGELOG.md").read_text(encoding="utf-8"))
    return next((entry["changes"] for entry in listed if entry["version"] == version), [])


def obstacles(version, repo=ROOT, api=API):
    """Powody, dla których tej wersji nie można teraz wydać."""
    found = []
    if _git(repo, "status", "--porcelain"):
        found.append("Są niezapisane zmiany w plikach.")
    if (branch := _git(repo, "branch", "--show-current")) != "main":
        found.append(f"Wydanie robi się z gałęzi main, a teraz jest {branch}.")
    if _git(repo, "ls-remote", "origin", "refs/heads/main").split()[:1] != [_git(repo, "rev-parse", "HEAD")]:
        found.append("Ten kod nie jest jeszcze wysłany na GitHuba.")
    if not whats_new(version, repo):
        found.append(f"W liście zmian nie ma nic o wersji {version}.")
    try:
        _call("GET", f"{api}/repos/{REPOSITORY}/git/ref/tags/v{version}")
        found.append(f"Wersja {version} już jest na GitHubie.")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
    return found


def tests():
    """Wszystkie testy, po kilka plików naraz. Zwraca to, co padło."""
    def run(file):
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", file], capture_output=True, text=True, cwd=ROOT)
        return [line for line in done.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))] or [f"{file.name}: testy się nie uruchomiły"] if done.returncode else []
    with ThreadPoolExecutor(4) as pool:
        return [line for lines in pool.map(run, sorted((ROOT / "tests").glob("test_*.py"))) for line in lines]


def prepare(folder):
    """Buduje aplikację, sprawdza ją i pakuje. Zwraca paczkę i plik z jej sumą kontrolną."""
    app = build_app.build(folder)
    if found := build_app.leaks(app):
        raise SystemExit("W paczce jest coś prywatnego:\n" + "\n".join(found))
    updates.check_app(app, VERSION)
    package, digest = folder / updates.PACKAGE, folder / f"{updates.PACKAGE}.sha256"
    package.unlink(missing_ok=True)
    subprocess.run(["ditto", "-c", "-k", "--keepParent", app, package], check=True)
    digest.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    return [package, digest]


def publish(version, points, commit, files, secret, api=API):
    """Wydanie jest szkicem, dopóki nie ma w nim obu plików. Gdy coś się nie uda, szkic znika."""
    releases, draft = f"{api}/repos/{REPOSITORY}/releases", None
    try:
        draft = json.loads(_call("POST", releases, secret, json.dumps({
            "tag_name": f"v{version}", "target_commitish": commit, "name": f"Short Manager {version}", "body": "\n".join(f"- {point}" for point in points), "draft": True}).encode()))
        for file in files:
            _call("POST", f"{draft['upload_url'].partition('{')[0]}?name={file.name}", secret, file.read_bytes(), "application/octet-stream")
        _call("PATCH", f"{releases}/{draft['id']}", secret, json.dumps({"draft": False, "make_latest": "true"}).encode())
    except OSError as error:
        code = getattr(error, "code", None)
        why = f"GitHub odmówił (kod {code})." if code in (401, 403, 404) else f"Nie udało się opublikować wydania: {error}"
        if draft:
            try:
                _call("DELETE", f"{releases}/{draft['id']}", secret)
            except OSError:
                why += " Na GitHubie został szkic wydania, usuń go ręcznie."
        raise SystemExit(why) from None


def check_public(version, package, api=API):
    """Pobiera wydanie bez tokenu, tak jak zrobi to aplikacja."""
    latest = json.loads(_call("GET", f"{api}/repos/{REPOSITORY}/releases/latest"))
    links = {asset["name"]: asset["browser_download_url"] for asset in latest["assets"]}
    wanted = hashlib.sha256(package.read_bytes()).hexdigest()
    if latest["tag_name"] != f"v{version}" or hashlib.sha256(_call("GET", links[updates.PACKAGE])).hexdigest() != wanted \
            or _call("GET", links[f"{updates.PACKAGE}.sha256"]).decode().split()[0] != wanted:
        raise SystemExit("Na GitHubie leży inna wersja niż ta, która miała się tam znaleźć.")


def main(arguments):
    public = "--publish" in arguments
    blocking = obstacles(VERSION) if public else []
    if blocking := blocking or tests():
        raise SystemExit("Wydania nie będzie:\n" + "\n".join(blocking))
    files = prepare(ROOT / "build")
    print(f"Paczka {VERSION} jest dobra: {files[0]}, {files[0].stat().st_size / 1e6:.0f} MB")
    if public:
        publish(VERSION, whats_new(VERSION), _git(ROOT, "rev-parse", "HEAD"), files, token())
        check_public(VERSION, files[0])
        print(f"Wydanie {VERSION} jest na GitHubie.")


if __name__ == "__main__":
    main(sys.argv[1:])
