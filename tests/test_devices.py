import pytest

from shortmanager.devices import Devices, WrongCode
from shortmanager.store import Store


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def devices(store, clock):
    return Devices(store, clock)


def wrong(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


def test_good_code_lets_a_device_in(devices):
    shown = devices.new_code()
    assert len(shown["code"]) == 6 and shown["code"].isdigit() and devices.code() == shown
    secret = devices.pair(shown["code"], "iPhone")
    assert devices.check(secret)["name"] == "iPhone" and [d["name"] for d in devices.all()] == ["iPhone"]


def test_code_may_be_typed_with_spaces(devices):
    code = devices.new_code()["code"]
    assert devices.pair(f" {code[:3]} {code[3:]} ", "iPhone")


def test_code_works_once(devices):
    code = devices.new_code()["code"]
    devices.pair(code, "iPhone")
    assert devices.code() is None
    with pytest.raises(WrongCode):
        devices.pair(code, "Obcy")


def test_code_expires(devices, clock):
    code = devices.new_code()["code"]
    clock.now += 15 * 60 + 1
    assert devices.code() is None
    with pytest.raises(WrongCode):
        devices.pair(code, "iPhone")


def test_five_wrong_tries_kill_the_code(devices, store):
    code = devices.new_code()["code"]
    for _ in range(5):
        with pytest.raises(WrongCode):
            devices.pair(wrong(code), "Obcy")
    with pytest.raises(WrongCode):
        devices.pair(code, "iPhone")
    assert devices.all() == [] and "kod" in store.journal()[0]["what"]


def test_new_code_replaces_the_old_one(devices):
    old = devices.new_code()["code"]
    while (new := devices.new_code()["code"]) == old:
        pass
    with pytest.raises(WrongCode):
        devices.pair(old, "Obcy")
    assert devices.pair(new, "iPhone")


@pytest.mark.parametrize("code", ["", "abc", "١٢٣٤٥٦"])
def test_without_a_code_nobody_gets_in(devices, code):
    with pytest.raises(WrongCode):
        devices.pair(code, "Obcy")


def test_secret_is_not_kept_and_survives_restart(devices, store, places, clock):
    secret = devices.pair(devices.new_code()["code"], "iPhone")
    waiting = devices.new_code()["code"]
    assert len(secret) >= 32 and secret.encode() not in places.state_file.read_bytes()
    again = Devices(Store(places.state_file), clock)
    assert again.check(secret)["name"] == "iPhone" and again.code() is None
    with pytest.raises(WrongCode):
        again.pair(waiting, "Obcy")


def test_removed_device_is_out_at_once(devices):
    first, second = (devices.pair(devices.new_code()["code"], "iPhone") for _ in range(2))
    assert [d["name"] for d in devices.all()] == ["iPhone", "iPhone (2)"]
    devices.remove(devices.check(first)["id"])
    assert devices.check(first) is None and devices.check(second)


@pytest.mark.parametrize("secret", ["", None, "zle", "x" * 5000])
def test_strangers_are_unknown(devices, secret):
    devices.pair(devices.new_code()["code"], "iPhone")
    assert devices.check(secret) is None


@pytest.mark.parametrize("name, shown", [("", "Urządzenie"), ("  \n ", "Urządzenie"), ("Mac\nw  salonie", "Mac w salonie"), ("x" * 500, "x" * 40)])
def test_name_is_tidy(devices, name, shown):
    devices.pair(devices.new_code()["code"], name)
    assert devices.all()[0]["name"] == shown


def test_last_visit_is_remembered(devices, clock):
    secret = devices.pair(devices.new_code()["code"], "iPhone")
    clock.now += 3600
    devices.check(secret)
    assert devices.all()[0]["seen"] == clock.now
