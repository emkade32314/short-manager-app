import pytest

from shortmanager import moments
from shortmanager.gemini import GeminiError


def raw(start, end, score=8, **extra):
    return {"start_s": start, "end_s": end, "title": "Tytuł rolki", "first_words": "a", "why": "b", "score": score, **extra}


def clean(*items, duration=3000, window=(600, 1200)):
    return moments.clean(list(items), duration, window)


def test_good_moment_passes():
    m = clean(raw(700, 740, latest_start_s=705))[0]
    assert (m["start_s"], m["end_s"], m["latest_start_s"], m["split_s"], m["title"]) == (700, 740, 705, None, "TYTUŁ ROLKI")


def test_times_outside_window_are_rejected_not_guessed():
    assert clean(raw(20, 60), raw(1500, 1540), raw(740, 700), raw("x", 5), {"title": "bez czasów"}, "śmieć") == []


def test_clock_notation_is_understood():
    assert clean(raw("11:40", "12:20"))[0]["start_s"] == 700


def test_too_short_and_too_weak_are_rejected():
    assert clean(raw(700, 710), raw(700, 740, score=5)) == []


def test_too_long_without_split_is_cut_to_a_minute():
    assert clean(raw(700, 790))[0]["end_s"] == 760


def test_long_scene_with_split_becomes_two_parts():
    m = clean(raw(700, 790, split_s=745))[0]
    one, two = moments.to_shorts(m)
    assert (one["start_s"], one["end_s"], one["part"]) == (700, 745, "PART 1")
    assert (two["start_s"], two["end_s"], two["part"]) == (745, 790, "PART 2")
    assert one["title"].endswith("PART 1") and two["title"].endswith("PART 2")
    assert two["latest_start_s"] == 745


def test_split_leaving_a_scrap_is_ignored():
    m = clean(raw(700, 790, split_s=780))[0]
    assert m["split_s"] is None and m["end_s"] == 760


def test_single_moment_has_no_part():
    only, = moments.to_shorts(clean(raw(700, 740))[0])
    assert only["part"] is None and only["title"] == "TYTUŁ ROLKI"


def test_latest_start_never_leaves_less_than_25_seconds():
    assert clean(raw(700, 740, latest_start_s=739))[0]["latest_start_s"] == 715
    assert clean(raw(700, 740, latest_start_s=600))[0]["latest_start_s"] == 700


def test_title_is_censored_and_reasonable_in_length():
    m = clean(raw(700, 740) | {"title": "zabójstwo " + "bardzo " * 20 + "długi"})[0]
    assert "*" in m["title"] and len(m["title"]) <= 60 and not m["title"].endswith(" ")


def test_choice_keeps_the_better_of_overlapping_ones():
    a, b, c = clean(raw(700, 740, 7), raw(705, 745, 9), raw(800, 840, 8))
    assert [m["score"] for m in moments.choose([a, b, c], 3000)] == [9, 8]


def test_number_of_moments_depends_on_film_length():
    many = [clean(raw(600 + i * 41, 600 + i * 41 + 40), window=(600, 3000))[0] for i in range(30)]
    assert len(moments.choose(many, 5000)) == 14
    assert len(moments.choose(many, 300)) == 3


@pytest.mark.parametrize("duration, expected", [
    (90, [(0, 90)]), (600, [(0, 600)]), (1000, [(0, 600), (540, 1000)]), (1150, [(0, 600), (540, 1140), (1080, 1150)][:2]),
])
def test_windows(duration, expected):
    got = moments.windows(duration)
    assert got[0] == expected[0] and got[-1][1] == duration
    assert all(b[0] < a[1] for a, b in zip(got, got[1:]))
    assert all(end - start >= 60 for start, end in got)


class FakeGemini:
    def __init__(self, answers):
        self.answers = answers

    def ask(self, parts, **_):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer, "m"


def test_find_goes_through_the_whole_film():
    g = FakeGemini([[raw(100, 140)], {"moments": [raw(700, 740, 9)]}])
    seen = []
    assert [m["start_s"] for m in moments.find(g, "u", 1000, seen.append)] == [700, 100]
    assert seen[-1] == 1


def test_find_without_moments_is_empty_but_failure_is_loud():
    assert moments.find(FakeGemini([[], []]), "u", 1000) == []
    with pytest.raises(GeminiError):
        moments.find(FakeGemini([GeminiError("x"), []]), "u", 1000)
