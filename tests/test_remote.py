"""Wejście z sieci: telefon i drugi komputer. Bez zapamiętanego urządzenia nie dostają niczego poza polem na kod."""
import http.client
import json
import socket
import threading
import time

import pytest

from shortmanager import network
from shortmanager.door import Door
from shortmanager.server import make_server

from test_server import FILM, World

EVERYTHING = ["/app.js", "/api/state", "/api/ideas", "/api/downloads", "/api/settings", "/api/devices", "/api/journal", "/api/models", "/api/nic"]


class Phone:
    """Przeglądarka na innym urządzeniu: pamięta ciasteczko, może trzymać jedno połączenie."""

    def __init__(self, port):
        self.port, self.cookie, self.line = port, None, None

    def ask(self, method, path, body=None, headers=None, connection=None):
        line = connection or http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {**({"Cookie": f"inne=1; {self.cookie}"} if self.cookie else {}), **({"Content-Type": "application/json"} if method == "POST" else {}), **(headers or {})}
        line.request(method, path, json.dumps(body or {}) if method == "POST" else None, headers)
        answer = line.getresponse()
        answer.content = answer.read()
        if fresh := answer.getheader("Set-Cookie"):
            self.cookie, self.cookie_rules = fresh.split(";")[0], fresh
        if not connection:
            line.close()
        return answer

    def get(self, path, **more):
        return self.ask("GET", path, **more)

    def post(self, path, body=None, **more):
        return self.ask("POST", path, body, **more)

    def pair(self, world, name="iPhone"):
        return self.post("/api/pair", {"code": world.app.devices.new_code()["code"], "name": name})


@pytest.fixture
def w(places, store):
    def make(app):
        return make_server(app, 0, remote=True, address="127.0.0.1")
    world = World(places, store, make_remote=make)
    world.remote = make(world.app)
    threading.Thread(target=world.remote.serve_forever, args=(0.01,), daemon=True).start()
    yield world
    world.app.door.close()
    world.server.shutdown()
    world.remote.shutdown()


@pytest.fixture
def phone(w):
    return Phone(w.remote.server_address[1])


def error(answer):
    return json.loads(answer.content)["error"]


def test_stranger_sees_only_the_field_for_the_code(phone):
    page = phone.get("/")
    assert page.status == 200 and b"/pair.js" in page.content and b"/app.js" not in page.content
    assert phone.get("/pair.js").status == 200 and phone.get("/style.css").status == 200
    for path in EVERYTHING:
        assert phone.get(path).status == 401, path


@pytest.mark.parametrize("path", ["/api/films", "/api/settings", "/api/devices/code", "/api/downloads"])
def test_stranger_cannot_change_anything(w, phone, path):
    assert phone.post(path, {"text": f"https://youtu.be/{FILM}"}).status == 401
    assert not w.store.films() and w.app.devices.code() is None


@pytest.mark.parametrize("cookie", ["sm_device=", "sm_device=zle", "sm_device=" + "x" * 43, "sm_device=../../etc"])
def test_made_up_device_is_a_stranger(w, phone, cookie):
    phone.pair(w)
    phone.cookie = cookie
    assert phone.get("/api/state").status == 401


def test_code_opens_the_whole_program(w, phone):
    assert phone.pair(w).status == 200
    assert b"/app.js" in phone.get("/").content
    for path in EVERYTHING[:-1]:
        assert phone.get(path).status == 200, path
    assert phone.post("/api/films", {"text": f"https://youtu.be/{FILM}"}).status == 200 and w.store.film(FILM)
    state = json.loads(phone.get("/api/state").content)
    assert state["device"] == w.app.devices.all()[0]["id"] and w.get("/api/state")[1]["device"] is None


def test_cookie_is_long_lived_and_out_of_reach_of_scripts(w, phone):
    phone.pair(w)
    rules = phone.cookie_rules
    assert "HttpOnly" in rules and "SameSite=Lax" in rules and "Max-Age=34560000" in rules and "Path=/" in rules
    phone.cookie_rules = None
    phone.get("/")
    assert phone.cookie_rules  # każda wizyta przedłuża ważność


def test_wrong_code_is_explained(w, phone):
    code = w.app.devices.new_code()["code"]
    answer = phone.post("/api/pair", {"code": f"{(int(code) + 1) % 10**6:06d}", "name": "iPhone"})
    assert (answer.status, error(answer)) == (400, "Zły kod.") and phone.cookie is None
    assert phone.post("/api/pair", {"code": 5}).status == 400 and w.app.devices.all() == []


@pytest.mark.parametrize("headers", [{"Host": "zly.pl"}, {"Host": "zly.pl:8770"}, {"Host": "192.168.1.5.zly.pl"}, {"Origin": "https://zly.pl"}, {"Origin": "null"},
                                     {"Host": "192.168.1.5:8770", "Origin": "http://192.168.1.5:3000"}])
def test_other_pages_in_the_browser_are_refused_even_with_the_cookie(w, phone, headers):
    phone.pair(w)
    assert phone.get("/api/state", headers=headers).status == 403
    assert phone.post("/api/films", {"text": f"https://youtu.be/{FILM}"}, headers=headers).status == 403
    w.app.devices.new_code()
    assert phone.post("/api/pair", {"code": "000000"}, headers=headers).status == 403
    assert not w.store.films()


@pytest.mark.parametrize("host", ["192.168.1.5:8770", "100.92.1.2:8770", "mac-domowy.local:8770", "mac.siec-domowa.ts.net:8770", "mac:8770"])
def test_own_addresses_are_let_in(w, phone, host):
    phone.pair(w)
    assert phone.get("/api/state", headers={"Host": host, "Origin": f"http://{host}"}).status == 200


def test_pretending_to_be_the_mac_gives_nothing(w, phone):
    port = w.port
    assert phone.get("/api/state", headers={"Host": f"127.0.0.1:{port}"}).status == 401
    assert w.get("/api/state")[0] == 200  # sam Mac niczego nie wpisuje


def test_things_only_the_mac_can_do(w, phone, tmp_path):
    phone.pair(w)
    w.picked = str(tmp_path)
    for path, body in (("/api/settings/choose-folder", {"which": "render_folder"}), ("/api/shorts/1/reveal", {}), ("/api/downloads/1/reveal", {})):
        answer = phone.post(path, body)
        assert answer.status == 403 and "na Macu" in error(answer)
    assert w.settings.get("render_folder") == "/gdzies/rolki" and w.revealed == []


def test_disconnected_device_is_out_even_on_an_open_line(w, phone):
    phone.pair(w)
    line = http.client.HTTPConnection("127.0.0.1", phone.port, timeout=5)
    assert phone.get("/api/state", connection=line).status == 200
    device = w.app.devices.all()[0]["id"]
    assert w.post(f"/api/devices/{device}/remove")[0] == 200
    assert phone.get("/api/state", connection=line).status == 401
    assert b"/pair.js" in phone.get("/").content


def test_list_of_devices(w, phone):
    assert w.get("/api/devices")[1]["devices"] == [] and w.get("/api/devices")[1]["code"] is None
    shown = w.post("/api/devices/code")[1]
    assert shown["code"] == w.app.devices.code() and shown["addresses"]
    phone.post("/api/pair", {"code": shown["code"]["code"], "name": "iPhone"})
    view = w.get("/api/devices")[1]
    assert view["code"] is None and [d["name"] for d in view["devices"]] == ["iPhone"]
    assert "secret" not in json.dumps(view)


# --- drzwi: gniazdo dla sieci ---

def knock(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


def test_network_socket_is_open_only_when_needed(places, store):
    ports = []

    def make(app):
        server = make_server(app, ports[0] if ports else 0, remote=True, address="127.0.0.1")
        ports.append(server.server_address[1])
        return server
    world = World(places, store, make_remote=make)
    try:
        app = world.app
        app.door.sync()
        assert not app.door.is_open and not ports
        code = world.post("/api/devices/code")[1]["code"]["code"]
        assert app.door.is_open and knock(ports[0])
        phone = Phone(ports[0])
        assert phone.post("/api/pair", {"code": code, "name": "iPhone"}).status == 200 and knock(ports[0])
        assert phone.post(f"/api/devices/{app.devices.all()[0]['id']}/remove").status == 200  # samo się odłącza i dostaje odpowiedź
        assert not app.door.is_open and not knock(ports[0])
        world.post("/api/devices/code")
        assert app.door.is_open and knock(ports[0])
    finally:
        world.app.door.close()
        world.server.shutdown()


def test_expired_code_closes_the_door(places, store):
    wanted = [True]
    door = Door(lambda: make_server(None, 0, remote=True, address="127.0.0.1"), lambda: wanted[0], store)
    door.sync(again_after=0.05)
    assert door.is_open
    wanted[0] = False
    door.waiting.join(2)
    assert not door.is_open


def test_busy_port_is_explained(places, store):
    def make(app):
        raise OSError("zajęty")
    world = World(places, store, make_remote=make)
    try:
        status, answer = world.post("/api/devices/code")
        assert status == 409 and "sieci" in answer["error"] and "sieci" in store.journal()[0]["what"]
        assert world.app.devices.code() is None
    finally:
        world.server.shutdown()


# --- adresy ---

IFCONFIG = """lo0: flags=8049<UP,LOOPBACK> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST> mtu 1500
\tinet6 fe80::1 prefixlen 64
\tinet 192.168.1.20 netmask 0xffffff00 broadcast 192.168.1.255
en5: flags=8863<UP> mtu 1500
\tinet 169.254.10.10 netmask 0xffff0000
bridge100: flags=8863<UP> mtu 1500
\tinet 192.168.64.1 netmask 0xffffff00
utun4: flags=8051<UP> mtu 1280
\tinet 100.92.1.2 --> 100.92.1.2 netmask 0xffffffff
"""


def test_addresses_to_type_on_the_phone():
    found = network.addresses(8770, {"ifconfig": IFCONFIG, "scutil": "Mac-domowy\n"}.get)
    assert [a["url"] for a in found] == ["http://100.92.1.2:8770", "http://Mac-domowy.local:8770", "http://192.168.1.20:8770"]
    assert "Tailscale" in found[0]["place"] and "domu" in found[1]["place"]


def test_addresses_without_network():
    assert network.addresses(8770, {"ifconfig": "lo0: flags\n\tinet 127.0.0.1\n", "scutil": "Mac"}.get) == []


# --- pobieranie plików na telefon ---

FILM_BYTES = bytes(range(256)) * 5000  # więcej niż jedna porcja wysyłania


@pytest.fixture
def reel(w, phone, tmp_path):
    folder = tmp_path / "tajny folder"
    folder.mkdir()
    file = folder / "ZAŻÓŁĆ GĘŚLĄ, „JAŹŃ”.mp4"
    file.write_bytes(FILM_BYTES)
    phone.pair(w)
    return f"/api/shorts/{w.film_with_reel(file=str(file))}/file", file


def test_reel_comes_whole_with_its_name(phone, reel):
    answer = phone.get(reel[0])
    assert (answer.status, answer.getheader("Content-Type"), answer.content == FILM_BYTES) == (200, "video/mp4", True)
    from urllib.parse import unquote
    name = answer.getheader("Content-Disposition")
    assert name.startswith("attachment") and unquote(name.split("filename*=UTF-8''")[1]) == reel[1].name
    assert answer.getheader("Accept-Ranges") == "bytes"
    assert "tajny" not in str(answer.getheaders())


@pytest.mark.parametrize("asked, start, end", [("bytes=0-99", 0, 100), ("bytes=1000-", 1000, None), ("bytes=-500", -500, None), ("bytes=1279990-9999999", 1279990, None)])
def test_interrupted_download_goes_on(phone, reel, asked, start, end):
    answer = phone.get(reel[0], headers={"Range": asked})
    part = FILM_BYTES[start:end]
    first = start % len(FILM_BYTES)
    assert (answer.status, answer.content == part) == (206, True)
    assert answer.getheader("Content-Range") == f"bytes {first}-{first + len(part) - 1}/{len(FILM_BYTES)}"


@pytest.mark.parametrize("asked", ["bytes=9999999-", "bytes=-0"])
def test_nothing_after_the_end(phone, reel, asked):
    answer = phone.get(reel[0], headers={"Range": asked})
    assert answer.status == 416 and answer.getheader("Content-Range") == f"bytes */{len(FILM_BYTES)}"


@pytest.mark.parametrize("asked", ["bytes=5-1", "bytes=a-b", "linie=0-5", "bytes=0-1,5-6", "bytes=-"])
def test_strange_range_gives_the_whole_file(phone, reel, asked):
    answer = phone.get(reel[0], headers={"Range": asked})
    assert answer.status == 200 and len(answer.content) == len(FILM_BYTES)


def test_changed_file_is_not_glued_to_the_old_half(phone, reel):
    mark = phone.get(reel[0]).getheader("ETag")
    assert phone.get(reel[0], headers={"Range": "bytes=10-", "If-Range": mark}).status == 206
    reel[1].write_bytes(FILM_BYTES[:-7])
    answer = phone.get(reel[0], headers={"Range": "bytes=10-", "If-Range": mark})
    assert answer.status == 200 and len(answer.content) == len(FILM_BYTES) - 7


def test_file_that_is_gone(w, phone, reel):
    reel[1].unlink()
    answer = phone.get(reel[0])
    assert answer.status == 404 and "nie ma już w folderze" in error(answer)
    assert phone.get("/api/shorts/999/file").status == 404 and phone.get("/api/shorts/../file").status == 404


def test_stranger_gets_no_files(w, phone, reel):
    phone.cookie = None
    assert phone.get(reel[0]).status == 401


def test_each_file_of_a_download(w, phone, tmp_path):
    phone.pair(w)
    files = [tmp_path / "Post 1.mp4", tmp_path / "Post 2.mp3"]
    for number, file in enumerate(files):
        file.write_bytes(b"plik%d" % number)
    download = w.store.add_download("https://www.tiktok.com/@a/video/1", "TikTok", "Post", "mp4", 1080)
    assert phone.get(f"/api/downloads/{download}/files/0").status == 404
    w.store.update_download(download, status="done", files=[str(f) for f in files])
    assert json.loads(phone.get("/api/downloads").content)["downloads"][0]["saved"] == 2
    answers = [phone.get(f"/api/downloads/{download}/files/{n}") for n in (0, 1, 2)]
    assert [a.status for a in answers] == [200, 200, 404] and [a.content for a in answers[:2]] == [b"plik0", b"plik1"]
    assert answers[1].getheader("Content-Type") == "audio/mpeg"


def test_phone_that_hangs_up_is_not_an_error(w, phone, reel, capfd):
    line = socket.create_connection(("127.0.0.1", phone.port))
    line.sendall(f"GET {reel[0]} HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: {phone.cookie}\r\n\r\n".encode())
    line.recv(100)
    line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
    line.close()
    assert phone.get("/api/state").status == 200
    time.sleep(0.3)
    assert "Traceback" not in capfd.readouterr().err and w.store.journal() == []


def test_line_cut_in_the_middle_of_a_question_is_not_an_error(phone, capfd):
    line = socket.create_connection(("127.0.0.1", phone.port))
    line.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n")
    time.sleep(0.1)
    line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
    line.close()
    time.sleep(0.2)
    assert "Traceback" not in capfd.readouterr().err
