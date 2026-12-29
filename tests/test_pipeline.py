import time
from pathlib import Path

import pytest

from shortmanager import faces, gemini, media, moments, places as places_module, render, template, youtube
from shortmanager.pipeline import Pipeline, pieces_length
from shortmanager.places import Places
from shortmanager.settings import Settings
from shortmanager.store import Store

URL = "https://youtu.be/aaaaaaaaaaa"
OTHER = "https://www.youtube.com/watch?v=bbbbbbbbbbb"


def moment(start, title="TYTUŁ", split=None):
    return {"start_s": start, "end_s": start + (80 if split else 40), "latest_start_s": start, "split_s": split, "title": title,
            "first_words": "", "why": "", "score": 8}


class Steps:
    """Podstawione kroki. `fail` to lista wyjątków do rzucenia przy kolejnych wywołaniach danego kroku."""

    def __init__(self, places):
        self.places, self.calls, self.fail, self.net = places, [], {}, True
        self.found = [moment(10, "PIERWSZA"), moment(100, "DRUGA"), moment(200, "TRZECIA")]
        self.no_opening = set()
        self.length = 40.0
        self.during = lambda step: None

    def _call(self, step, what):
        self.calls.append((step, what))
        self.during(step)
        if self.fail.get(step):
            error = self.fail[step].pop(0)
            if error:
                raise error

    def online(self):
        return self.net

    def download(self, film, progress, tell):
        self._call("download", film["id"])
        progress(0.5)
        file = self.places.films / f"{film['id']}.mp4"
        file.write_bytes(b"film")
        return {"file": str(file), "title": "Film", "duration": 1000.0}

    def moments(self, film, progress, known, save):
        self._call("moments", film["id"])
        return self.found

    def openings(self, film, shorts, progress):
        self._call("openings", len(shorts))
        return [None if s["title"] in self.no_opening else {"kind": "natural", "start_s": s["start_s"], "end_s": s["end_s"], "hook": None} for s in shorts]

    def words(self, film, shorts):
        self._call("words", [s["title"] for s in shorts])
        return [[[[s["start_s"], s["start_s"] + 1, s["title"]]]] for s in shorts]

    def missing(self):
        self._call("missing", None)
        return []

    def render(self, film, short, out, progress):
        self._call("render", short["title"])
        progress(0.5)
        Path(out).write_bytes(short["title"].encode())
        return self.length

    def count(self, step):
        return sum(1 for name, _ in self.calls if name == step)


class World:
    def __init__(self, tmp_path):
        self.places = Places(tmp_path / "ustawienia", tmp_path / "dane")
        self.places.ensure()
        self.folder = tmp_path / "rolki"
        self.folder.mkdir()
        self.settings = Settings(self.places.settings_file)
        self.settings.update({"render_folder": str(self.folder)})
        self.store = Store(self.places.state_file)
        self.steps = Steps(self.places)
        self.now = 1000.0
        self.restart()

    def restart(self):
        self.p = Pipeline(self.places, self.settings, self.store, self.steps, clock=lambda: self.now)
        self.p.recover()

    def run(self, limit=60):
        while limit and self.p.tick():
            limit -= 1
        assert limit, "kolejka się zapętliła"

    @property
    def film(self):
        return self.store.film("aaaaaaaaaaa")

    def shorts(self):
        return {s["title"]: s for s in self.store.shorts("aaaaaaaaaaa")}

    def files(self):
        return sorted(p.stem for p in self.folder.iterdir())


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_link_becomes_finished_reels(w):
    assert w.p.add(f"{URL} https://www.youtube.com/watch?v=aaaaaaaaaaa&t=5s\nto nie link") == {
        "added": ["aaaaaaaaaaa"], "existing": ["aaaaaaaaaaa"], "bad": ["to", "nie", "link"]}
    w.run()
    assert w.film["status"] == "done" and w.film["title"] == "Film"
    assert w.files() == ["DRUGA", "PIERWSZA", "TRZECIA"]
    assert all(s["status"] == "done" and Path(s["file"]).exists() for s in w.shorts().values())
    assert not list(w.places.ready.iterdir()) and not w.store.journal()


def test_films_go_in_order(w):
    w.p.add(f"{URL} {OTHER}")
    w.run()
    assert [what for step, what in w.steps.calls if step == "download"] == ["aaaaaaaaaaa", "bbbbbbbbbbb"]
    assert w.steps.calls.index(("download", "bbbbbbbbbbb")) > w.steps.calls.index(("render", "TRZECIA"))


def test_restart_in_the_middle_of_rendering(w):
    w.p.add(URL)
    while w.steps.count("render") < 2:
        w.p.tick()
    second = w.shorts()["DRUGA"]["id"]
    w.store.update_short(second, status="rendering", file=None)
    (w.folder / "DRUGA.mp4").unlink()
    w.store.update_film("aaaaaaaaaaa", status="rendering")
    w.restart()
    w.run()
    assert w.files() == ["DRUGA", "PIERWSZA", "TRZECIA"]
    assert w.steps.count("download") == w.steps.count("moments") == w.steps.count("openings") == 1
    assert [what for step, what in w.steps.calls if step == "render"] == ["PIERWSZA", "DRUGA", "DRUGA", "TRZECIA"]


def test_unplugged_disk_waits_and_goes_on_by_itself(w, monkeypatch):
    plugged = [True]
    monkeypatch.setattr(places_module, "volume_ready", lambda path: plugged[0])
    w.p.add(URL)

    def unplug(step):
        if step == "render" and w.steps.count("render") == 2:
            plugged[0] = False
            raise OSError("Input/output error")
    w.steps.during = unplug
    w.run()
    assert w.film["status"] == "waiting" and "dysk" in w.film["message"].lower()
    assert not w.p.tick()
    w.steps.during, plugged[0] = (lambda step: None), True
    w.run()
    assert w.film["status"] == "done" and w.files() == ["DRUGA", "PIERWSZA", "TRZECIA"]
    assert w.steps.count("download") == 1 and not w.store.journal()


def test_gemini_limit_waits_as_long_as_needed_and_lets_others_work(w):
    w.steps.fail["moments"] = [gemini.GeminiBusy(retry_after=3600)]
    w.p.add(f"{URL} {OTHER}")
    w.run()
    assert w.film["status"] == "waiting" and w.film["retry_at"] == 4600
    assert w.store.film("bbbbbbbbbbb")["status"] == "done"
    w.now = 4601
    w.run()
    assert w.film["status"] == "done" and not w.store.journal()


def test_no_internet_is_not_an_error(w):
    w.steps.net = False
    w.steps.fail["download"] = [youtube.DownloadFailed("sieć")] * 5
    w.p.add(URL)
    for _ in range(5):
        w.run()
        w.now += 61
    assert w.film["status"] == "waiting" and "internet" in w.film["message"].lower() and w.film["attempts"] == 0


def test_broken_download_is_tried_three_times(w):
    w.steps.fail["download"] = [youtube.DownloadFailed("zerwane")] * 3
    w.p.add(URL)
    for _ in range(4):
        w.run()
        w.now += 3600
    assert w.steps.count("download") == 3
    assert w.film["status"] == "error" and "zerwane" in w.film["message"]
    entry, = w.store.journal()
    assert entry["what"] and entry["todo"]
    w.p.retry("aaaaaaaaaaa")
    w.run()
    assert w.film["status"] == "done"


@pytest.mark.parametrize("step, error", [
    ("download", youtube.VideoUnavailable("Film jest prywatny.")), ("download", youtube.NotEnoughSpace("Brak miejsca.")),
    ("moments", gemini.GeminiKeyError("Zły klucz.")), ("openings", faces.NoPhotos("Baza zdjęć jest pusta."))])
def test_things_only_the_user_can_fix_stop_at_once(w, step, error):
    w.steps.fail[step] = [error]
    w.p.add(URL)
    w.run()
    assert w.film["status"] == "error" and w.film["message"] == str(error)
    assert w.steps.count(step) == 1 and len(w.store.journal()) == 1


def test_missing_after_effects_is_named(w):
    w.steps.missing = lambda: ["After Effects", "czcionka Veneer-Regular"]
    w.p.add(URL)
    w.run()
    assert w.film["status"] == "error"
    assert "After Effects" in w.film["message"] and "Veneer" in w.film["message"]
    assert w.steps.count("render") == 0


def test_one_bad_reel_does_not_stop_the_rest(w):
    w.steps.fail["render"] = [None, template.TemplateError("After Effects padł")]
    w.p.add(URL)
    w.run()
    assert w.files() == ["PIERWSZA", "TRZECIA"]
    assert w.shorts()["DRUGA"]["status"] == "error" and "padł" in w.shorts()["DRUGA"]["message"]
    assert w.film["status"] == "done" and len(w.store.journal()) == 1
    w.p.retry("aaaaaaaaaaa")
    w.run()
    assert w.files() == ["DRUGA", "PIERWSZA", "TRZECIA"] and w.steps.count("openings") == 1


def test_reel_with_a_wrong_start_gets_a_new_one_when_retried(w):
    w.steps.fail["render"] = [render.BadReel("Na początku gotowej rolki nie widać twarzy.")]
    w.p.add(URL)
    w.run()
    assert w.shorts()["PIERWSZA"]["status"] == "error"
    w.p.retry("aaaaaaaaaaa")
    w.run()
    assert w.shorts()["PIERWSZA"]["status"] == "done" and w.steps.calls.count(("openings", 1)) == 1


def test_unexpected_error_does_not_kill_the_queue(w):
    w.steps.fail["moments"] = [ZeroDivisionError("ups")]
    w.p.add(f"{URL} {OTHER}")
    w.run()
    assert w.film["status"] == "error" and w.store.film("bbbbbbbbbbb")["status"] == "done"
    assert "ZeroDivisionError" in w.store.journal()[0]["details"]


def test_moment_without_patec_is_rejected_with_a_reason(w):
    w.steps.no_opening = {"DRUGA"}
    w.p.add(URL)
    w.run()
    assert w.files() == ["PIERWSZA", "TRZECIA"]
    assert w.shorts()["DRUGA"]["status"] == "rejected" and "Patec" in w.shorts()["DRUGA"]["message"]
    w.steps.no_opening = set()
    w.p.retry("aaaaaaaaaaa")
    w.run()
    assert w.shorts()["DRUGA"]["status"] == "done"


def test_pair_goes_out_together_or_not_at_all(w):
    w.steps.found = [moment(10, "PARA", split=50), moment(200, "INNA")]
    w.steps.no_opening = {"PARA PART 2"}
    w.p.add(URL)
    w.run()
    assert w.files() == ["INNA"]
    assert w.shorts()["PARA PART 1"]["status"] == w.shorts()["PARA PART 2"]["status"] == "rejected"


def test_film_without_moments(w):
    w.steps.found = []
    w.p.add(URL)
    w.run()
    assert w.film["status"] == "done" and "moment" in w.film["message"]
    assert w.steps.count("openings") == 0


def test_unavailable_folder_keeps_reels_until_it_is_back(w, tmp_path):
    w.settings.update({"render_folder": str(tmp_path / "nie ma")})
    w.p.add(URL)
    w.run()
    assert w.film["status"] == "done"
    assert {s["status"] for s in w.shorts().values()} == {"waiting_folder"}
    assert len(list(w.places.ready.iterdir())) == 3
    w.settings.update({"render_folder": str(w.folder)})
    w.now += 61
    w.run()
    assert w.files() == ["DRUGA", "PIERWSZA", "TRZECIA"] and w.steps.count("render") == 3
    assert {s["status"] for s in w.shorts().values()} == {"done"}


def test_new_title_renders_only_that_reel(w):
    w.p.add(URL)
    w.run()
    short = w.shorts()["DRUGA"]
    w.p.retitle(short["id"], " lepszy   tytuł ")
    assert (w.folder / "DRUGA.mp4").exists()  # stara zostaje, dopóki nowa nie jest gotowa
    w.run()
    assert w.files() == ["LEPSZY TYTUŁ", "PIERWSZA", "TRZECIA"]
    assert w.steps.calls[-1] == ("render", "LEPSZY TYTUŁ") and w.steps.count("render") == 4


def test_failed_new_title_keeps_the_old_reel(w):
    w.p.add(URL)
    w.run()
    w.steps.fail["render"] = [template.TemplateError("nie")]
    w.p.retitle(w.shorts()["DRUGA"]["id"], "NOWY")
    w.run()
    assert "DRUGA" in w.files() and "NOWY" not in w.files()


@pytest.mark.parametrize("title", ["", "   ", "X" * 61])
def test_bad_new_title_is_refused(w, title):
    w.p.add(URL)
    w.run()
    with pytest.raises(ValueError):
        w.p.retitle(w.shorts()["DRUGA"]["id"], title)


def test_new_title_when_the_film_is_no_longer_on_disk(w):
    w.p.add(URL)
    w.run()
    (w.places.films / "aaaaaaaaaaa.mp4").unlink()
    w.p.retitle(w.shorts()["DRUGA"]["id"], "NOWY")
    w.run()
    assert "NOWY" in w.files() and w.steps.count("download") == 2 and w.steps.count("moments") == 1


def test_removed_film_leaves_finished_reels(w):
    w.p.add(URL)
    w.run()
    (w.places.films / "inny film.mp4").write_bytes(b"x")
    w.p.remove("aaaaaaaaaaa")
    assert not w.store.films() and w.files() == ["DRUGA", "PIERWSZA", "TRZECIA"]
    assert [p.name for p in w.places.films.iterdir()] == ["inny film.mp4"]


@pytest.mark.parametrize("step", ["download", "moments", "openings", "render"])
def test_film_removed_while_it_is_being_worked_on(w, step):
    w.steps.during = lambda now: w.p.remove("aaaaaaaaaaa") if now == step and w.film else None
    w.p.add(f"{URL} {OTHER}")
    w.run()
    assert [f["id"] for f in w.store.films()] == ["bbbbbbbbbbb"] and w.store.film("bbbbbbbbbbb")["status"] == "done"
    assert [p.name for p in w.places.films.iterdir()] == ["bbbbbbbbbbb.mp4"]
    assert not list(w.places.ready.iterdir()) and not w.store.journal()


def test_worker_thread_starts_works_and_stops(w):
    w.p.start()
    w.p.add(URL)
    deadline = time.time() + 10
    while w.film["status"] != "done" and time.time() < deadline:
        time.sleep(0.02)
    w.p.stop()
    assert w.film["status"] == "done"


def test_stopping_the_program_is_not_an_error(w):
    w.p.add(URL)
    w.p.tick()
    w.steps.during = lambda step: w.p.stop()
    w.steps.moments = lambda film, progress, known, save: progress(0.5)
    w.p.stop()
    w.p.tick()
    assert w.film["status"] != "error" and not w.store.journal()


def test_analysed_parts_of_a_film_are_not_asked_twice():
    class Client:
        asked = 0

        def ask(self, parts, **options):
            self.asked += 1
            if self.asked == 2:
                raise gemini.GeminiBusy(retry_after=60)
            return [{**moment(100 if self.asked == 1 else 900), "score": 8}], "m"
    client, known = Client(), {}
    with pytest.raises(gemini.GeminiBusy):
        moments.find(client, URL, 1100, known=known, save=known.update)
    assert len(moments.find(client, URL, 1100, known=known, save=known.update)) == 2
    assert client.asked == 3


def test_the_end_of_a_film_is_announced_once(w):
    told = []
    w.p.tell = lambda film, title, text: told.append((title, text))
    w.p.add(URL)
    w.run()
    assert len(told) == 1 and told[0][0] == "Rolki gotowe" and "gotowe: " in told[0][1]


def test_film_that_stopped_is_announced(w):
    told = []
    w.p.tell = lambda film, title, text: told.append((title, text))
    w.steps.fail["download"] = [youtube.VideoUnavailable("Film jest prywatny.")]
    w.p.add(URL)
    w.run()
    assert len(told) == 1 and told[0][0] == "Film się zatrzymał" and "prywatny" in told[0][1]


# --- napisy, cisza i przekleństwa ---

def test_words_are_not_collected_when_everything_is_off(w):
    w.p.add(URL)
    w.run()
    assert w.steps.count("words") == 0 and w.film["status"] == "done"


@pytest.mark.parametrize("name", ["captions", "cut_silence", "mute_curses"])
def test_words_are_collected_once_for_the_whole_film(w, name):
    w.settings.update({name: True})
    w.p.add(URL)
    w.run()
    assert [what for step, what in w.steps.calls if step == "words"] == [["PIERWSZA", "DRUGA", "TRZECIA"]]
    assert w.shorts()["DRUGA"]["speech"] == [[[100, 101, "DRUGA"]]]
    order = [step for step, _ in w.steps.calls if step in ("openings", "words", "render")]
    assert order == ["openings", "words", "render", "render", "render"] and w.film["status"] == "done"


def test_limit_on_words_waits_and_keeps_the_openings(w):
    w.settings.update({"captions": True})
    w.steps.fail["words"] = [gemini.GeminiBusy(retry_after=3600)]
    seen = []
    w.steps.during = lambda step: seen.append((step, w.film["status"]))
    w.p.add(URL)
    w.run()
    assert w.film["status"] == "waiting" and ("words", "listening") in seen
    w.now = 4601
    w.run()
    assert w.film["status"] == "done" and w.steps.count("openings") == 1 and not w.store.journal()


def test_when_words_never_come_the_way_out_is_named(w):
    w.settings.update({"captions": True})
    w.steps.fail["words"] = [gemini.GeminiError("Modelu nie ma.")] * 3
    w.p.add(URL)
    for _ in range(3):
        w.run()
        w.now += 10000
    assert w.film["status"] == "error" and "wyłącz" in w.store.journal()[0]["todo"]


def test_reel_made_earlier_gets_words_when_it_is_rendered_again(w):
    w.p.add(URL)
    w.run()
    w.settings.update({"captions": True})
    w.p.retitle(w.shorts()["DRUGA"]["id"], "NOWA")
    w.run()
    assert [what for step, what in w.steps.calls if step == "words"] == [["NOWA"]]


def test_new_opening_needs_new_words(w):
    w.settings.update({"captions": True})
    w.steps.fail["render"] = [render.BadReel("Na początku gotowej rolki nie widać twarzy.")]
    w.p.add(URL)
    w.run()
    assert w.shorts()["PIERWSZA"]["speech"] is None
    w.p.retry("aaaaaaaaaaa")
    w.run()
    assert w.shorts()["PIERWSZA"]["status"] == "done" and w.steps.calls.count(("words", ["PIERWSZA"])) == 1


def test_list_shows_how_long_the_finished_reel_is(w):
    w.steps.length = 33.4
    w.p.add(URL)
    while w.steps.count("openings") == 0:
        w.p.tick()
    assert pieces_length(w.shorts()["DRUGA"]) == 40
    w.run()
    assert pieces_length(w.shorts()["DRUGA"]) == 33


def test_working_means_a_step_is_running_now(w):
    seen = []
    w.steps.during = lambda step: seen.append(w.p.working)
    w.steps.fail["moments"] = [gemini.GeminiBusy(retry_after=3600)]
    w.p.add(URL)
    w.run()
    assert seen and all(seen) and w.film["status"] == "waiting" and not w.p.working  # czekanie na limit to nie praca
