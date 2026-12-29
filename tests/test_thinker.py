import pytest

from shortmanager import gemini, guidelines, ideas, sources, thinker
from shortmanager.settings import Settings
from shortmanager.sources import Source
from shortmanager.store import Store

IDEA = {"title": "Utknąłem", "format": "Ciasno", "first_second": {"frame": "a", "sentence": "b", "caption": "c"}, "steps": [], "length_s": 40,
        "context": "", "facts": [], "ending": "", "checklist": []}


class Brain:
    """Udaje Gemini, Wikipedię i linki. `fail` to kolejka błędów dla kroku."""

    def __init__(self):
        self.calls, self.fail, self.during = [], {}, {}

    def _step(self, name, *what):
        self.calls.append((name, *what))
        if self.during.get(name):
            self.during.pop(name)()
        if self.fail.get(name):
            raise self.fail[name].pop(0)

    def sketch(self, client, rules, topic, source, known):
        self._step("sketch", topic, source and source.title, tuple(known))
        return [{"title": "Utknąłem", "format": "", "situation": "", "search": [["Jaskinia", "pl"]]}, {"title": "Drugi", "format": "", "situation": "", "search": []}]

    def write(self, client, rules, sketches, found, material):
        self._step("write", tuple(len(f) for f in found), material and material.title)
        return [{**IDEA, "title": s["title"]} for s in sketches], "pisarz"

    def review(self, client, rules, points, written, writer, topic, material):
        self._step("review", tuple(points), writer, topic, material and material.title)
        return written

    def wikipedia(self, query, lang):
        self._step("wikipedia", query, lang)
        return [Source("Jaskinia", "https://pl.wikipedia.org/wiki/J", "tekst")]

    def from_link(self, url):
        self._step("link", url)
        return Source("Artykuł", url, "treść")


class World:
    def __init__(self, places, store, monkeypatch):
        self.places, self.store, self.now, self.brain, self.online = places, store, 1000.0, Brain(), True
        self.settings = Settings(places.settings_file)
        self.settings.update({"gemini_keys": ["k"]})
        places.guidelines.write_bytes(b"plik")
        monkeypatch.setattr(guidelines, "read", lambda path: "# Checklista\n- Punkt?" if path.exists() else (_ for _ in ()).throw(guidelines.BadGuidelines("Nie ma pliku.")))
        for name in ("sketch", "write", "review"):
            monkeypatch.setattr(ideas, name, getattr(self.brain, name))
        for name in ("wikipedia", "from_link"):
            monkeypatch.setattr(sources, name, getattr(self.brain, name))
        self.fresh()

    def fresh(self):
        self.t = thinker.Thinker(self.settings, self.places, self.store, clock=lambda: self.now, online=lambda: self.online)

    def run(self):
        for _ in range(20):
            if not self.t.tick():
                return
        raise AssertionError("praca się zapętliła")

    def names(self):
        return [c[0] for c in self.brain.calls]

    def titles(self):
        return [i["title"] for i in self.store.ideas()]


@pytest.fixture
def w(places, store, monkeypatch):
    return World(places, store, monkeypatch)


def test_from_click_to_ideas(w):
    w.t.ask("jaskinie")
    w.run()
    assert w.titles() == ["Utknąłem", "Drugi"] and w.store.idea_jobs() == []
    assert w.brain.calls == [("sketch", "jaskinie", None, ()), ("wikipedia", "Jaskinia", "pl"), ("write", (1, 0), None), ("review", ("Punkt?",), "pisarz", "jaskinie", None)]
    assert w.store.idea(w.store.ideas()[0]["id"])["body"]["format"] == "Ciasno"


def test_same_question_goes_to_wikipedia_once(w, monkeypatch):
    same = {"format": "", "situation": "", "search": [["Jaskinia", "pl"]]}
    monkeypatch.setattr(ideas, "sketch", lambda *a: [{"title": "Jeden", **same}, {"title": "Dwa", **same}, {"title": "Trzy", **same}])
    w.t.ask("")
    w.run()
    assert w.names().count("wikipedia") == 1 and ("write", (1, 1, 1), None) in w.brain.calls


def test_known_names_go_to_the_next_question(w):
    w.t.ask("")
    w.run()
    w.t.ask("")
    w.run()
    assert w.brain.calls[-4][:1] + w.brain.calls[-4][3:] == ("sketch", ("Utknąłem", "Drugi"))


def test_link_in_the_topic_becomes_material(w):
    w.t.ask("zrób coś z https://example.com/wyspa ale śmieszne")
    w.run()
    assert w.brain.calls[0] == ("link", "https://example.com/wyspa") and w.brain.calls[1][:3] == ("sketch", "zrób coś z ale śmieszne", "Artykuł")
    assert w.brain.calls[-2] == ("write", (1, 0), "Artykuł")


def test_quota_after_sketches_waits_and_does_not_ask_again(w):
    w.brain.fail["write"] = [gemini.GeminiBusy(600)]
    w.t.ask("")
    w.run()
    job, = w.store.idea_jobs()
    assert job["status"] == "waiting" and job["retry_at"] == w.now + 600 and not w.titles()
    w.now += 601
    w.fresh()  # po drodze program mógł się zrestartować
    w.run()
    assert w.titles() == ["Utknąłem", "Drugi"] and w.names().count("sketch") == 1 and w.names().count("wikipedia") == 1


def test_silent_wikipedia_waits_and_then_goes_on_without_sources(w):
    w.brain.fail["wikipedia"] = [sources.Unavailable("cisza")] * thinker.WIKI_TRIES
    w.t.ask("")
    for _ in range(thinker.WIKI_TRIES - 1):
        w.run()
        assert w.store.idea_jobs()[0]["status"] == "waiting"
        w.now += 1000
    w.run()
    assert w.titles() == ["Utknąłem", "Drugi"] and w.brain.calls[-2] == ("write", (0, 0), None)
    assert "Wikipedia" in w.store.journal()[0]["what"]


@pytest.mark.parametrize("break_it, word", [
    (lambda w: w.settings.update({"gemini_keys": []}), "klucz"),
    (lambda w: w.places.guidelines.unlink(), "pliku"),
    (lambda w: w.brain.fail.update(sketch=[gemini.GeminiKeyError("Gemini nie przyjmuje klucza.")]), "klucza"),
    (lambda w: w.brain.fail.update(link=[sources.BadLink("Ta strona się nie otwiera.")]), "strona"),
])
def test_what_the_user_must_fix_is_said_at_once(w, break_it, word):
    break_it(w)
    w.t.ask("https://example.com/x")
    w.run()
    job, = w.store.idea_jobs()
    assert job["status"] == "error" and word in job["message"].lower()


def test_retry_after_an_error(w):
    w.brain.fail["write"] = [ValueError("niespodzianka")]
    w.t.ask("")
    w.run()
    job, = w.store.idea_jobs()
    assert job["status"] == "error" and "niespodzianka" in w.store.journal()[0]["details"]
    w.t.retry(job["id"])
    w.run()
    assert w.titles() and not w.store.idea_jobs()


def test_passing_trouble_is_retried_a_few_times(w):
    w.brain.fail["write"] = [ideas.NoIdeas("pusto")] * thinker.ATTEMPTS
    w.t.ask("")
    for _ in range(thinker.ATTEMPTS):
        w.run()
        w.now += 10_000
    assert w.store.idea_jobs()[0]["status"] == "error" and w.names().count("write") == thinker.ATTEMPTS


def test_no_internet_waits(w):
    w.online = False
    w.brain.fail["sketch"] = [gemini.GeminiBusy(300)]
    w.t.ask("")
    w.run()
    assert "internet" in w.store.idea_jobs()[0]["message"].lower()


def test_interrupted_work_goes_on_after_a_restart(w, places):
    job = w.t.ask("")
    w.store.update_idea_job(job, status="working")
    w.store = Store(places.state_file)
    w.fresh()
    w.t.recover()
    w.run()
    assert w.titles() == ["Utknąłem", "Drugi"]


def test_quota_before_the_review_keeps_the_written_ideas(w):
    w.brain.fail["review"] = [gemini.GeminiBusy(600)]
    w.t.ask("")
    w.run()
    w.now += 601
    w.run()
    assert w.titles() == ["Utknąłem", "Drugi"] and w.names().count("write") == 1


def test_all_ideas_rejected_means_starting_over(w):
    w.brain.fail["review"] = [ideas.AllRejected("Żaden pomysł nie przeszedł kontroli.")]
    w.t.ask("")
    w.run()
    w.now += 10_000
    w.run()
    assert w.titles() == ["Utknąłem", "Drugi"] and w.names().count("sketch") == 2


def test_starting_over_has_an_end(w):
    w.brain.fail["review"] = [ideas.AllRejected("Żaden pomysł nie przeszedł kontroli.") for _ in range(20)]
    w.t.ask("")
    for _ in range(10):
        w.run()
        w.now += 10_000
    assert w.store.idea_jobs()[0]["status"] == "error" and w.names().count("sketch") == thinker.ATTEMPTS


@pytest.mark.parametrize("moment", ["sketch", "wikipedia", "write", "review"])
def test_cancelled_work_leaves_nothing(w, moment):
    job = w.t.ask("")
    w.brain.during[moment] = lambda: w.t.cancel(job)
    w.run()
    assert not w.titles() and not w.store.idea_jobs() and not w.store.journal()


def test_working_job_cannot_be_started_twice(w):
    job = w.t.ask("")
    w.brain.during["sketch"] = lambda: w.t.retry(job)
    w.run()
    assert w.names().count("sketch") == 1 and w.titles() == ["Utknąłem", "Drugi"]


def test_marking_and_removing(w):
    w.t.ask("")
    w.run()
    first, second = (i["id"] for i in w.store.ideas())
    w.store.update_idea(first, done=1)
    w.store.remove_idea(second)
    assert [(i["id"], i["done"]) for i in w.store.ideas()] == [(first, 1)]
    assert "body" not in w.store.ideas()[0]


def test_removed_name_does_not_come_back(w):
    w.t.ask("")
    w.run()
    w.store.remove_idea(w.store.ideas()[0]["id"])
    w.t.ask("")
    w.run()
    assert w.brain.calls[-4][3] == ("Utknąłem", "Drugi")


def test_background_thread_starts_and_stops(w):
    import time
    w.t.start()
    w.t.ask("")
    for _ in range(200):
        if w.titles():
            break
        time.sleep(0.01)
    w.t.stop()
    assert w.titles() == ["Utknąłem", "Drugi"] and not w.t._thread.is_alive()


def test_end_and_trouble_are_announced(w):
    told = []
    w.t.tell = lambda job, title, text: told.append((title, text))
    w.t.ask("jaskinie")
    w.run()
    assert told == [("Pomysły gotowe", "jaskinie")]
    w.places.guidelines.unlink()
    w.t.ask("")
    w.run()
    assert len(told) == 2 and told[1][0] == "Pomysły nie powstały" and "pliku" in told[1][1]
