import json

import pytest

from shortmanager import gemini, ideas
from shortmanager.sources import Source

RULES = "# Zasady\nZaczynaj od akcji.\n# Checklista\n- Pierwszy kadr pokazuje akcję?\n- Koniec spełnia obietnicę?\n- Temat jest świeży?"
POINTS = ["Pierwszy kadr pokazuje akcję?", "Koniec spełnia obietnicę?", "Temat jest świeży?"]
MINE = Source("Kopalnia", "https://pl.wikipedia.org/wiki/Kopalnia", "Szyb ma głębokość 1300 metrów i jest najgłębszy w kraju. Zjazd klatką trwa dwie minuty.")
CAVE = Source("Jaskinia", "https://pl.wikipedia.org/wiki/Jaskinia", "Najwęższe przejście ma 25 centymetrów szerokości.")


class FakeGemini:
    def __init__(self, answer):
        self.answer, self.asked, self.options = answer, [], []

    def ask(self, parts, **options):
        self.options.append(options)
        self.asked.append("\n".join(p["text"] for p in parts))
        return self.answer, "model"


def sketch(title="Zjechałem 1300 metrów pod ziemię", **more):
    return {"title": title, "format": "Wyczyn", "situation": "Zjazd klatką.", "search": [{"q": "Kopalnia", "lang": "pl"}], **more}


def full(nr=1, **more):
    return {"nr": nr, "title": "Zjechałem 1300 metrów pod ziemię", "format": "Wyczyn z jasnym celem", "length_s": 40,
            "first_second": {"frame": "Klatka rusza w dół", "sentence": "Jeśli lina puści…", "caption": "1300 METRÓW"},
            "steps": [{"from_s": 0, "to_s": 2, "see": "Lina", "say": "Jeśli lina puści…"}, {"from_s": 2, "to_s": 40, "see": "Dno", "say": "Jesteśmy."}],
            "context": "Najgłębszy szyb w kraju.", "ending": "Widać dno.",
            "facts": [{"text": "Szyb ma 1300 metrów.", "source": 1, "quote": "Szyb ma głębokość 1300 metrów"}], **more}


def write(answer, sketches=None, found=None, material=None):
    client = FakeGemini(answer)
    ready, model = ideas.write(client, RULES, sketches or [sketch()], found or [[MINE]], material)
    assert model == "model"
    return ready, client


def test_sketches_follow_the_rules_and_the_topic():
    client = FakeGemini([sketch(), sketch("Spałem w jaskini"), {"title": ""}, "śmieć"])
    found = ideas.sketch(client, RULES, "kopalnie", MINE, ["Zabrali nam paszporty"])
    assert [s["title"] for s in found] == ["Zjechałem 1300 metrów pod ziemię", "Spałem w jaskini"]
    question = client.asked[0]
    for word in ("Zaczynaj od akcji.", "legalnie", "kopalnie", "Zjazd klatką trwa dwie minuty.", "Zabrali nam paszporty"):
        assert word in question


def test_topic_has_the_last_word():
    """Model czyta najuważniej koniec polecenia. Temat na początku pomijał i brał przykłady z wytycznych."""
    for topic, source, words in (("kopalnie {w} Polsce", None, ["kopalnie {w} Polsce"]), ("", MINE, [MINE.title]), ("zjazd", MINE, ["zjazd", MINE.title])):
        client = FakeGemini([sketch()])
        ideas.sketch(client, RULES, topic, source, [])
        last = client.asked[0].split("Zwróć tablicę JSON")[1]
        assert all(word in last for word in words) and "WSZYSTKIE" in last
    client = FakeGemini([sketch()])
    ideas.sketch(client, RULES, "", None, [])
    assert "WSZYSTKIE" not in client.asked[0]


def test_examples_from_the_guidelines_are_not_new_ideas():
    rules = RULES + "\n- Wyczyn | Największa ścianka w Polsce 815k · Zostałem Ironmanem"
    client = FakeGemini([sketch("Największa ścianka w Polsce!"), sketch("Zostałem Ironmanem"), sketch("Zostałem"), sketch("Największa ścianka w Polsce nocą")])
    assert [s["title"] for s in ideas.sketch(client, rules, "", None, [])] == ["Zostałem", "Największa ścianka w Polsce nocą"]


def test_no_repeats_of_names_already_on_the_list():
    client = FakeGemini([sketch("Zabrali nam PASZPORTY!"), sketch("Nowy"), sketch("nowy")])
    assert [s["title"] for s in ideas.sketch(client, RULES, "", None, ["Zabrali nam paszporty"])] == ["Nowy"]


def test_search_terms_are_cleaned():
    client = FakeGemini([sketch(search=[{"q": " Kopalnia  Rudna ", "lang": "xx"}, {"q": ""}, "Szyb", {"q": "Mine", "lang": "en"}, {"q": "czwarte"}])])
    assert ideas.sketch(client, RULES, "", None, [])[0]["search"] == [["Kopalnia Rudna", "pl"], ["Szyb", "pl"]]


def test_whole_idea():
    (idea,), client = write([full()])
    assert idea["title"] == "Zjechałem 1300 metrów pod ziemię" and idea["length_s"] == 40
    assert idea["first_second"] == {"frame": "Klatka rusza w dół", "sentence": "Jeśli lina puści…", "caption": "1300 METRÓW"}
    assert [(s["from_s"], s["to_s"]) for s in idea["steps"]] == [(0, 2), (2, 40)]
    assert idea["facts"] == [{"text": "Szyb ma 1300 metrów.", "quote": "Szyb ma głębokość 1300 metrów", "source_title": "Kopalnia", "source_url": MINE.url}]
    assert MINE.text in client.asked[0] and "Zaczynaj od akcji." in client.asked[0]


@pytest.mark.parametrize("fact", [
    {"text": "Szyb ma 1300 metrów.", "source": 1, "quote": "Szyb jest głęboki na 1300 metrów"},      # zmyślony cytat
    {"text": "Szyb ma 1500 metrów.", "source": 1, "quote": "Szyb ma głębokość 1300 metrów"},         # liczba nie z cytatu
    {"text": "Szyb ma 1300 metrów.", "source": 2, "quote": "Szyb ma głębokość 1300 metrów"},         # cytat z innego tekstu
    {"text": "Szyb ma 1300 metrów.", "source": 99, "quote": "Szyb ma głębokość 1300 metrów"},
    {"text": "Szyb ma 1300 metrów.", "source": None, "quote": None},
    {"text": "Szyb ma 1300 metrów."},
])
def test_fact_without_proof_has_no_link(fact):
    (idea,), _ = write([full(facts=[fact])], found=[[MINE, CAVE]])
    assert idea["facts"] == [{"text": fact["text"], "quote": "", "source_title": "", "source_url": ""}]


def test_fact_must_come_from_a_source_of_its_own_idea():
    fact = {"text": "Przejście ma 25 cm.", "source": 2, "quote": "Najwęższe przejście ma 25 centymetrów szerokości"}
    two = [sketch(), sketch("Utknąłem")]
    found, _ = write([full(1, facts=[fact]), full(2, title="Utknąłem", facts=[fact])], two, [[MINE], [CAVE]])
    assert [i["facts"][0]["source_url"] for i in found] == ["", CAVE.url]


def test_shared_source_is_sent_once():
    found, client = write([full(1), full(2, title="Utknąłem")], [sketch(), sketch("Utknąłem")], [[MINE], [MINE, CAVE]])
    assert [i["facts"][0]["source_url"] for i in found] == [MINE.url] * 2
    assert client.asked[0].count(MINE.text) == client.asked[0].count(CAVE.text) == 1
    assert "Źródła do tego pomysłu: 1\n" in client.asked[0] + "\n" and "Źródła do tego pomysłu: 1, 2" in client.asked[0]


def test_material_from_the_link_serves_every_idea_and_is_sent_once():
    fact = {"text": "Przejście ma 25 cm.", "source": 1, "quote": "Najwęższe przejście ma 25 centymetrów szerokości"}
    two = [sketch(), sketch("Utknąłem")]
    found, client = write([full(1, facts=[fact]), full(2, title="Utknąłem", facts=[fact])], two, [[MINE], []], CAVE)
    assert [i["facts"][0]["source_url"] for i in found] == [CAVE.url] * 2 and client.asked[0].count(CAVE.text) == 1


def review(answer, count=1):
    written, _ = write([full(n, title=f"Pomysł {n}") for n in range(1, count + 1)], [sketch(f"Pomysł {n}") for n in range(1, count + 1)], [[MINE]] * count)
    client = FakeGemini(answer)
    return ideas.review(client, RULES, POINTS, written, "model"), client


MARKS = [{"nr": 1, "ok": True, "note": "Klatka w ruchu"}, {"nr": 3, "ok": None, "note": "Znasz kanał"}, {"nr": 2, "ok": "tak"}]


def test_another_model_marks_the_checklist():
    (idea,), client = review([{"nr": 1, "reject": "", "checklist": MARKS, "to_check": ["Czy wpuszczą z kamerą?", 5, " "]}])
    assert idea["checklist"] == [{"point": POINTS[0], "ok": True, "note": "Klatka w ruchu"}, {"point": POINTS[1], "ok": None, "note": ""},
                                 {"point": POINTS[2], "ok": None, "note": "Znasz kanał"}]
    assert idea["to_check"] == ["Czy wpuszczą z kamerą?"] and client.options[0]["skip_models"] == {"model"}
    assert "Klatka rusza w dół" in client.asked[0] and POINTS[1] in client.asked[0]


def test_nonsense_is_dropped_and_unmarked_ideas_stay():
    found, _ = review([{"nr": 1, "reject": "Nikt nie zbiegnie tylu pięter w minutę."}, {"nr": 2, "reject": "", "checklist": MARKS}], count=3)
    assert [i["title"] for i in found] == ["Pomysł 2", "Pomysł 3"] and [c["ok"] for c in found[1]["checklist"]] == [None] * 3


@pytest.mark.parametrize("odd", [[1], {"a": 1}, None, "1", True])
def test_odd_numbers_in_the_review_do_no_harm(odd):
    (idea,), _ = review([{"nr": odd, "reject": "x"}, {"nr": 1, "checklist": [{"nr": odd, "ok": False}, MARKS[0]]}])
    assert [c["ok"] for c in idea["checklist"]][1:] == [None, None]


def test_when_everything_is_nonsense_there_are_no_ideas():
    with pytest.raises(ideas.AllRejected):
        review([{"nr": 1, "reject": "Tego miejsca nie ma."}])


def test_review_knows_the_ordered_topic():
    written, _ = write([full()])
    client = FakeGemini([{"nr": 1}])
    ideas.review(client, RULES, POINTS, written, "model", "kopalnie", CAVE)
    assert "kopalnie" in client.asked[0] and CAVE.title in client.asked[0]


@pytest.mark.parametrize("wait, asked", [(9 * 3600, 2), (300, 1)])
def test_ready_ideas_do_not_wait_until_morning_for_another_model(wait, asked):
    class Tired(FakeGemini):
        def ask(self, parts, **options):
            answer = super().ask(parts, **options)
            if options.get("skip_models"):
                raise gemini.GeminiBusy(wait)
            return answer
    written, _ = write([full()])
    client = Tired([{"nr": 1, "checklist": MARKS}])
    if asked == 2:
        assert ideas.review(client, RULES, POINTS, written, "model")[0]["checklist"][0]["ok"] is True
    else:
        with pytest.raises(gemini.GeminiBusy):
            ideas.review(client, RULES, POINTS, written, "model")
    assert len(client.asked) == asked


def test_guidelines_without_a_checklist_give_no_marks():
    written, _ = write([full()])
    assert ideas.review(FakeGemini([{"nr": 1}]), "zasady", [], written, "model")[0]["checklist"] == []


@pytest.mark.parametrize("broken", [{"steps": []}, {"steps": "nie lista"}, {"title": " "}, {"first_second": None}])
def test_unusable_idea_is_dropped_and_the_rest_stays(broken):
    found, _ = write([{**full(1), **broken}, full(2, title="Utknąłem")], [sketch(), sketch("Utknąłem")], [[MINE], [CAVE]])
    assert [i["title"] for i in found] == ["Utknąłem"]


def test_nothing_usable_is_an_error():
    with pytest.raises(ideas.NoIdeas):
        write([{"title": "x"}])
    with pytest.raises(ideas.NoIdeas):
        ideas.sketch(FakeGemini([]), RULES, "", None, [])


def test_broken_times_do_not_break_the_idea():
    steps = [{"from_s": "0", "to_s": 3, "see": "A", "say": "B"}, {"from_s": 9, "to_s": 5, "see": "C"}, {"see": "bez czasu"}, {"from_s": 3, "to_s": 31, "say": "D"}]
    (idea,), _ = write([full(steps=steps, length_s="czterdzieści")])
    assert [(s["from_s"], s["to_s"], s["see"], s["say"]) for s in idea["steps"]] == [(0, 3, "A", "B"), (3, 31, "", "D")]
    assert idea["length_s"] == 31


def test_copied_text_has_everything():
    facts = [{"text": "Szyb ma 1300 metrów.", "source": 1, "quote": "Szyb ma głębokość 1300 metrów"}, {"text": "Bez dowodu."}]
    written, _ = write([full(facts=facts)])
    text = ideas.as_text(ideas.review(FakeGemini([{"nr": 1, "checklist": MARKS, "to_check": ["Czy wpuszczą z kamerą?"]}]), RULES, POINTS, written, "model")[0])
    for part in ("Zjechałem 1300 metrów pod ziemię", "Wyczyn z jasnym celem", "40 s", "Klatka rusza w dół", "1300 METRÓW", "0:02–0:40", "Dno", "Jesteśmy.",
                 "Najgłębszy szyb w kraju.", "Szyb ma 1300 metrów.", MINE.url, "Bez dowodu. (do sprawdzenia)", "Czy wpuszczą z kamerą?", "Widać dno.", "Pierwszy kadr pokazuje akcję?"):
        assert part in text
    assert json.dumps(text)
