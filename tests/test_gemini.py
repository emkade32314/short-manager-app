import json

import pytest

from shortmanager import gemini
from shortmanager.gemini import Gemini, GeminiBusy, GeminiError, GeminiKeyError, as_list, image, parse_json, text

OK = (200, {"candidates": [{"content": {"parts": [{"text": "myślę", "thought": True}, {"text": '{"ok": 1}'}]}}]})
BUSY = (503, {"error": {"message": "high demand"}})


def quota(delay=None):
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}] if delay else []
    return 429, {"error": {"message": "quota", "details": details}}


class Fake:
    def __init__(self, answers):
        self.answers, self.calls, self.slept = answers, [], []

    def transport(self, url, headers, body, timeout):
        model, key = url.split("/models/")[1].split(":")[0], headers["x-goog-api-key"]
        self.calls.append((model, key))
        self.last_url, self.last_body = url, json.loads(body)
        answer = self.answers(model, key) if callable(self.answers) else self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def client(fake, keys=("KLUCZ-A",), models=("m1", "m2"), clock=lambda: 1000.0):
    return Gemini(list(keys), list(models), transport=fake.transport, sleep=fake.slept.append, clock=clock)


def test_answer_skips_thoughts():
    assert client(Fake([OK])).ask([text("x")]) == ({"ok": 1}, "m1")


def test_quota_moves_on_and_is_remembered():
    fake = Fake([quota("40s"), OK, OK])
    g = client(fake)
    assert g.ask([text("x")])[1] == "m2"
    assert g.ask([text("x")])[1] == "m2"
    assert [m for m, _ in fake.calls] == ["m1", "m2", "m2"]


def test_quota_ends_after_given_time():
    now = [0.0]
    fake = Fake([quota("40s"), OK, OK])
    g = client(fake, clock=lambda: now[0])
    g.ask([text("x")])
    now[0] = 41
    assert g.ask([text("x")])[1] == "m1"


def test_second_key_is_used_when_first_runs_out():
    fake = Fake(lambda model, key: quota() if key == "KLUCZ-A" else OK)
    assert client(fake, keys=("KLUCZ-A", "KLUCZ-B")).ask([text("x")]) == ({"ok": 1}, "m1")
    assert fake.calls[:2] == [("m1", "KLUCZ-A"), ("m1", "KLUCZ-B")]


def test_all_limits_used_says_when_to_come_back():
    with pytest.raises(GeminiBusy) as e:
        client(Fake(lambda *_: quota("40s"))).ask([text("x")])
    assert e.value.retry_after == pytest.approx(40, abs=1)


def test_overload_waits_and_tries_again():
    fake = Fake([BUSY, BUSY, BUSY, OK])
    assert client(fake).ask([text("x")])[1] == "m2"
    assert fake.slept == [20]


def test_overload_everywhere_gives_up_politely():
    fake = Fake(lambda *_: BUSY)
    with pytest.raises(GeminiBusy):
        client(fake).ask([text("x")])
    assert fake.slept == [20, 60]


def test_hanging_model_is_left_alone_for_a_while():
    now = [0.0]
    fake = Fake(lambda model, key: TimeoutError() if model == "m1" else OK)
    g = client(fake, clock=lambda: now[0])
    assert g.ask([text("x")])[1] == g.ask([text("x")])[1] == "m2"
    assert [m for m, _ in fake.calls] == ["m1", "m2", "m2"]
    now[0] = 301
    g.ask([text("x")])
    assert [m for m, _ in fake.calls][3:] == ["m1", "m2"]


def test_overloaded_models_are_tried_when_nothing_else_is_left():
    fake = Fake([BUSY, OK, quota("40s"), OK])
    g = client(fake)
    g.ask([text("x")])
    assert g.ask([text("x")])[1] == "m1"


def test_no_network_is_busy_not_error():
    with pytest.raises(GeminiBusy):
        client(Fake(lambda *_: OSError("brak sieci"))).ask([text("x")])


def test_bad_key_is_named_without_showing_it():
    fake = Fake(lambda *_: (400, {"error": {"message": "API key not valid. KLUCZ-A"}}))
    with pytest.raises(GeminiKeyError) as e:
        client(fake).ask([text("x")])
    assert "KLUCZ-A" not in str(e.value) and "KLUCZ-A" not in fake.last_url


def test_one_bad_key_does_not_stop_the_good_one():
    fake = Fake(lambda model, key: (403, {"error": {"message": "denied"}}) if key == "KLUCZ-A" else OK)
    assert client(fake, keys=("KLUCZ-A", "KLUCZ-B")).ask([text("x")])[0] == {"ok": 1}


def test_missing_model_is_skipped():
    assert client(Fake([(404, {}), OK])).ask([text("x")])[1] == "m2"


def test_unreadable_answer_goes_to_next_model():
    broken = (200, {"candidates": [{"content": {"parts": [{"text": "przepraszam"}]}}]})
    assert client(Fake([broken, OK])).ask([text("x")])[1] == "m2"


def test_refused_request_is_an_error():
    with pytest.raises(GeminiError):
        client(Fake(lambda *_: (400, {"error": {"message": "zły obraz"}}))).ask([text("x")])


def test_skip_models_when_there_is_a_choice():
    assert client(Fake([OK])).ask([text("x")], skip_models=["m1"])[1] == "m2"
    assert client(Fake([OK]), models=["m1"]).ask([text("x")], skip_models=["m1"])[1] == "m1"


def test_no_key():
    with pytest.raises(GeminiKeyError):
        client(Fake([]), keys=()).ask([text("x")])


@pytest.mark.parametrize("raw", ['```json\n[1, 2]\n```', '[1, 2]\ndopisek', 'Oto wynik: [1, 2]', '[1, 2]'])
def test_json_in_wrapping(raw):
    assert parse_json(raw) == [1, 2]


def test_image_part(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(b"abc")
    assert image(p) == {"inlineData": {"mimeType": "image/png", "data": "YWJj"}}


def test_list_packed_in_an_object():
    assert as_list({"moments": [1]}) == [1] and as_list([1]) == [1] and as_list({"a": 2}) == [] and as_list(None) == []


def test_available_models():
    def transport(url, headers, body, timeout):
        assert "tajny" not in url and headers["x-goog-api-key"] == "tajny" and body is None
        names = {"gemini-9-pro": "generateContent", "gemini-9-flash-tts": "generateContent", "gemini-embedding-1": "embedContent", "gemma-9": "generateContent"}
        return 200, {"models": [{"name": f"models/{n}", "supportedGenerationMethods": [m]} for n, m in names.items()]}
    assert gemini.available("tajny", transport) == ["gemini-9-pro"]


def test_bad_key_is_recognised_before_it_is_saved():
    with pytest.raises(gemini.GeminiKeyError):
        gemini.available("zly", lambda *a: (400, {}))
