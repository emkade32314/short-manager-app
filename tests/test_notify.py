import http.server
import json
import threading

import pytest

from shortmanager import notify
from shortmanager.notify import BadAddress, Later, Notifier, Rejected, address
from shortmanager.settings import Settings, import_from_old

NTFY, BARK = "https://ntfy.sh/moj-tajny-temat", "https://api.day.app/TajnyKluczBark99"


@pytest.mark.parametrize("typed, kept", [
    (" https://ntfy.sh/moj-tajny-temat ", NTFY), ("ntfy.sh/moj-tajny-temat/", NTFY), ("https://api.day.app/TajnyKluczBark99/Treść powiadomienia", BARK),
    ("http://192.168.1.5:8080/dom", "http://192.168.1.5:8080/dom")])
def test_address_is_recognised(typed, kept):
    assert address(typed) == kept


@pytest.mark.parametrize("typed", ["", "abc", "https://ntfy.sh", "https://ntfy.sh/a/b", "ftp://ntfy.sh/a", "http://ntfy.sh/temat", "https://ja:haslo@ntfy.sh/a", "https://api.day.app/", "https://ntfy.sh/zły temat", "https://ntfy.sh:abc/a", "https://[::1/a"])
def test_wrong_address_is_refused(typed):
    with pytest.raises(BadAddress):
        address(typed)


class World:
    def __init__(self, places, store):
        self.now, self.sent, self.trouble = 1000.0, [], {}
        self.store, self.settings = store, Settings(places.settings_file)
        self.settings.update({"notify_targets": [NTFY, BARK]})
        self.notifier = Notifier(self.settings, store, send=self.send, clock=lambda: self.now)

    def send(self, url, body):
        for word, error in self.trouble.items():
            if word in url:
                raise error
        self.sent.append((url, body))


@pytest.fixture
def w(places, store):
    return World(places, store)


def test_both_kinds_get_the_message(w):
    w.notifier.tell("Rolki gotowe", "Film: 4")
    w.notifier.tick()
    assert w.sent[0] == ("https://ntfy.sh", {"topic": "moj-tajny-temat", "title": "Rolki gotowe", "message": "Film: 4"})
    url, body = w.sent[1]
    assert url == "https://api.day.app/push" and (body["device_key"], body["title"], body["body"]) == ("TajnyKluczBark99", "Rolki gotowe", "Film: 4")
    w.notifier.tick()
    assert len(w.sent) == 2


def test_no_internet_tries_again_later(w):
    w.trouble = {"": Later("brak sieci")}
    w.notifier.tell("A", "B")
    w.notifier.tick()
    w.trouble = {}
    w.notifier.tick()
    assert w.sent == []  # jeszcze za wcześnie
    w.now += 61
    w.notifier.tick()
    assert len(w.sent) == 2 and w.store.journal() == []


def test_dead_address_is_reported_once_and_does_not_block_the_other(w):
    w.trouble = {"ntfy": Rejected("404")}
    w.notifier.tell("A", "B")
    for _ in range(3):
        w.notifier.tick()
        w.now += 61
    assert len(w.sent) == 1 and len(w.store.journal()) == 1
    entry = w.store.journal()[0]
    assert "ntfy.sh" in entry["what"] and "moj-tajny-temat" not in json.dumps(entry)


def test_long_silence_gives_up(w):
    w.trouble = {"": Later("brak sieci")}
    w.notifier.tell("A", "B")
    for _ in range(200):
        w.notifier.tick()
        w.now += 61
    assert w.notifier.waiting() == 0 and len(w.store.journal()) == 2


def test_secrets_and_paths_stay_home(w):
    w.notifier.tell("Błąd", 'klucz AIza' + "x" * 30 + ' plik "/Volumes/Maks T7/PROJEKTY/dane/film.mp4" i ktos@example.com')
    w.notifier.tick()
    text = json.dumps(w.sent, ensure_ascii=False)
    assert "AIza" not in text and "Maks" not in text and "example.com" not in text and "film.mp4" in text


def test_short_work_is_not_worth_a_message(w):
    w.notifier.finished({"created": w.now - 60}, "Plik pobrany", "x")
    w.notifier.tick()
    assert w.sent == []
    w.notifier.finished({"created": w.now - 600}, "Plik pobrany", "x")
    w.notifier.tick()
    assert len(w.sent) == 2


def test_trial_message_says_what_went_wrong(w):
    w.notifier.test()
    assert len(w.sent) == 2
    w.trouble = {"day.app": Rejected("400")}
    with pytest.raises(Rejected, match="api.day.app"):
        w.notifier.test()


@pytest.mark.parametrize("status, outcome", [(200, None), (404, Rejected), (429, Later), (500, Later)])
def test_real_request(status, outcome):
    got = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.headers["Content-Type"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(status)
            self.end_headers()

        def log_message(self, *args):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        if outcome:
            with pytest.raises(outcome):
                notify.post(url, {"title": "Żółw"})
        else:
            notify.post(url, {"title": "Żółw"})
        assert got == [("application/json", {"title": "Żółw"})]
    finally:
        server.shutdown()
        server.server_close()
    with pytest.raises(Later):
        notify.post(url, {})


def test_addresses_come_from_the_old_program_only_once(places, tmp_path):
    old = tmp_path / "stary"
    old.mkdir()
    (old / "config.json").write_text(json.dumps({"ntfy_topic": "moj-tajny-temat", "bark_url": BARK, "notify_enabled": True, "gemini_api_key": "AIzaStary"}))
    settings = Settings(places.settings_file)
    assert "powiadomienia" in import_from_old(settings, places, old)
    assert settings.get("notify_targets") == [NTFY, BARK]
    settings.update({"notify_targets": [], "gemini_keys": []})
    import_from_old(settings, places, old)
    assert settings.get("notify_targets") == [] and settings.get("gemini_keys") == []  # usunięte zostaje usunięte


def test_notifications_turned_off_in_the_old_program_stay_off(places, tmp_path):
    old = tmp_path / "stary"
    old.mkdir()
    (old / "config.json").write_text(json.dumps({"ntfy_topic": "temat", "notify_enabled": False}))
    settings = Settings(places.settings_file)
    import_from_old(settings, places, old)
    assert settings.get("notify_targets") == []


def test_strange_answer_does_not_stop_the_rest(monkeypatch):
    import http.client

    def strange(*args, **kw):
        raise http.client.BadStatusLine("?")
    monkeypatch.setattr(notify.urllib.request, "urlopen", strange)
    with pytest.raises(Later):
        notify.post("https://ntfy.sh", {})
