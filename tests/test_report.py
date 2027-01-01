import json

from shortmanager import VERSION
from shortmanager.store import hide_paths

from test_server import FILM, KEY, w  # noqa: F401


def test_folders_disappear_and_file_names_stay():
    assert hide_paths('File "/Volumes/Maks T7/PROJEKTY/x y/pipeline.py", line 5') == 'File "…/pipeline.py", line 5'
    assert hide_paths("/Users/ktos/Movies/film.mp4 oraz ~/Library/Application Support/x.json") == "…/film.mp4 oraz …/x.json"
    assert hide_paths("Folder /Volumes/Maks's Umbrel/rolki") == "Folder …/rolki"
    for alone in ("/Volumes/Maks T7", "/Users/ktos", "/Volumes/Maks T7/"):
        assert "Maks" not in hide_paths(alone) and "ktos" not in hide_paths(alone)
    assert hide_paths("Zwykłe zdanie: 1/2 i https://pl.wikipedia.org/wiki/A") == "Zwykłe zdanie: 1/2 i https://pl.wikipedia.org/wiki/A"


def test_report_has_what_is_needed_and_nothing_private(w):  # noqa: F811
    w.film_with_reel(status="error", message="Coś nie wyszło", file="/Volumes/Tajny Dysk/rolki/TYTUŁ.mp4")
    w.settings.update({"notify_targets": ["https://ntfy.sh/moj-tajny-temat"], "render_folder": "/Volumes/Tajny Dysk/rolki"})
    w.store.log("Shorts", "Render padł", why="bo tak", details=f'klucz {KEY}\n  File "/Volumes/Tajny Dysk/program/pipeline.py", line 5\n/Users/ktos/x ktos@example.com')
    w.settings.update({"captions": True, "mute_curses": True})
    status, report = w.get("/api/report")
    assert status == 200
    for word in (VERSION, "Włączone: napisy, wyciszanie przekleństw", "macOS", "Film", "Coś nie wyszło", "Render padł", "bo tak", "pipeline.py", "line 5"):
        assert word in report, word
    for secret in (KEY, KEY[-4:], "Tajny Dysk", "/Volumes", "/Users", "ktos", "example.com", "moj-tajny-temat", str(w.places.work)):
        assert secret not in report, secret


def test_report_is_a_file_to_send(w):  # noqa: F811
    import http.client
    connection = http.client.HTTPConnection("127.0.0.1", w.port, timeout=5)
    connection.request("GET", "/api/report")
    answer = connection.getresponse()
    assert "attachment" in answer.getheader("Content-Disposition") and ".txt" in answer.getheader("Content-Disposition")
    connection.close()


def test_report_of_an_empty_program(w):  # noqa: F811
    w.settings.update({"gemini_keys": [], "render_folder": ""})
    assert w.get("/api/report")[0] == 200


def test_notifications_in_settings(w, monkeypatch):  # noqa: F811
    address = "https://ntfy.sh/moj-tajny-temat"
    view = w.post("/api/settings", {"add_notify": " ntfy.sh/moj-tajny-temat "})[1]
    assert view["notify"] == [{"place": "ntfy.sh", "tail": "emat"}] and w.settings.get("notify_targets") == [address]
    assert "moj-tajny" not in json.dumps(w.get("/api/settings")[1])
    assert w.post("/api/settings", {"add_notify": address})[0] == 400 and w.post("/api/settings", {"add_notify": "bzdura"})[0] == 400
    sent = []
    monkeypatch.setattr(w.app.notifier, "_send", lambda url, body: sent.append(url))
    assert w.post("/api/notify/test")[0] == 200 and sent == ["https://ntfy.sh"]
    assert w.post("/api/settings", {"remove_notify": "emat"})[1]["notify"] == []
    assert w.post("/api/notify/test")[0] == 400


def test_film_id_is_known(w):  # noqa: F811
    w.film_with_reel()
    assert FILM in w.get("/api/report")[1]
