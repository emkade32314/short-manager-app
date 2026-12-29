import pytest

from shortmanager import cut
from shortmanager.cut import Cut, pauses, plan

LOUD, QUIET, STEP = 1000.0, 10.0, 0.025


def natural(start=100.0, end=140.0):
    return {"kind": "natural", "start_s": start, "end_s": end, "hook": None}


def with_hook(start=100.0, end=140.0, hook=(120.0, 123.0)):
    return {"kind": "cold_open", "start_s": start, "end_s": end, "hook": {"start_s": hook[0], "end_s": hook[1]}}


def sound(*parts):
    return [level for level, seconds in parts for _ in range(round(seconds / STEP))]


def words(*items):
    return [[s, e, w] for s, e, w in items]


# --- pauzy ---

def test_pause_leaves_a_margin_on_both_sides():
    assert pauses(sound((LOUD, 10), (QUIET, 2), (LOUD, 10)), 100.0) == [(110.15, 111.85)]


def test_short_pause_and_slightly_quieter_place_stay():
    assert pauses(sound((LOUD, 10), (QUIET, 0.55), (LOUD, 5), (LOUD / 10, 2), (LOUD, 10)), 0) == []


def test_silent_film_has_no_pauses_to_cut():
    assert pauses([0.0] * 400, 0) == [] and pauses([], 0) == []


# --- kawałki ---

def test_everything_off_is_the_reel_as_before():
    assert plan(natural()) == Cut(((100.0, 40.0),))
    assert plan(with_hook()).pieces == ((120.0, 3.0), (100.0, 40.0)) and plan(with_hook()).length == 43


def test_pauses_are_cut_out_in_whole_frames():
    found = plan(natural(), [[]], [(110.013, 112.0), (120.0, 121.5)], fps=25)
    assert found.pieces == ((100.0, 10.04), (112.0, 8.0), (121.5, 18.5))
    assert found.length == pytest.approx(36.54)


def test_quiet_word_saves_its_pause():
    assert plan(natural(), [words((111, 111.3, "ciii"))], [(110, 112), (120, 121)]).pieces == ((100.0, 20.0), (121, 19.0))


def test_checked_face_and_the_ending_are_untouched():
    found = plan(natural(), [[]], [(100.5, 101.5), (102.0, 104.0), (139.0, 140.0)])
    assert found.pieces == ((100.0, 2.52), (104.0, 35.0), (139.6, pytest.approx(0.4)))
    assert plan(natural(), [[]], [(100.5, 102.6), (139.5, 140)]).pieces == ((100.0, 40.0),)


def test_hook_is_never_cut_but_the_moment_after_it_can_be():
    found = plan(with_hook(), [[], []], [(100.52, 102.0), (121.0, 122.0)])
    assert found.pieces == ((120.0, 3.0), (100.0, 0.52), (102.0, 19.0), (122.0, 18.0))


# --- napisy ---

def captions(*items, opening=None, quiet=(), **more):
    return plan(opening or natural(), [words(*items)], quiet, captions=True, **more).captions


def test_captions_are_short_and_break_after_a_sentence():
    found = captions((101, 101.2, "Ale"), (101.2, 101.4, "jest"), (101.4, 101.9, "zimno."), (102, 102.3, "Mamy"), (102.3, 102.6, "to."))
    assert [text for *_, text in found] == ["Ale jest zimno", "Mamy to"]
    assert found[0][:2] == (1.0, 2.0) and found[1][0] == 2.0  # krótka przerwa: napis nie mruga


def test_long_sentence_is_split():
    found = captions(*((100 + i * 0.3, 100.3 + i * 0.3, w) for i, w in enumerate("możemy powoli myśleć o spaniu bo jutro czeka nas ciężki dzień".split())))
    assert all(len(text) <= 22 and len(text.split()) <= 4 for *_, text in found)
    assert " ".join(text for *_, text in found) == "możemy powoli myśleć o spaniu bo jutro czeka nas ciężki dzień"
    assert all(a[1] <= b[0] for a, b in zip(found, found[1:]))


def test_question_marks_stay_and_lonely_dashes_go():
    assert [text for *_, text in captions((101, 101.3, "Co?"), (103, 103.1, "-"), (105, 105.3, "Nic,"))] == ["Co?", "Nic"]


def test_glued_words_get_their_space_back():
    assert captions((101, 101.3, "bardzo"), (101.3, 102, "dużo.jechać"), (102, 102.2, "2.5"))[0][2] == "bardzo dużo. jechać 2.5"


def test_stretched_word_does_not_hang():
    start, end, _ = captions((110, 113.5, "zimno."))[0]
    assert start == 10 and end == pytest.approx(11.2)


def test_very_short_word_stays_long_enough_to_read():
    assert captions((110, 110.05, "Ej!"))[0][:2] == (10, 10.5)


def test_captions_move_with_the_cut():
    found = captions((105, 105.5, "przed"), (115, 115.5, "po"), quiet=[(108, 112)])
    assert [(s, e) for s, e, _ in found] == [(5, 5.5), (11, 11.5)]


def test_hook_has_its_own_captions_even_from_the_same_scene():
    same = words((120.5, 121, "Nie!"))
    found = plan(with_hook(), [same, words((119, 119.4, "Stój."), (120.5, 121, "Nie!"))], captions=True).captions
    assert [(s, text) for s, _, text in found] == [(0.5, "Nie!"), (22, "Stój"), (23.5, "Nie!")]


def test_captions_end_with_their_piece():
    found = plan(with_hook(), [words((122.7, 123, "Ej!")), words((100, 100.4, "Dobra"))], captions=True).captions
    assert found[0][1] <= 3 and found[1][0] == 3


def test_curse_has_stars_in_captions():
    assert "*" in captions((101, 101.4, "kurwa,"), (101.4, 101.8, "zimno"))[0][2]


# --- wyciszenia ---

def test_only_curses_are_muted():
    found = plan(natural(), [words((101, 101.4, "kurwa,"), (102, 102.4, "krew"), (103, 103.4, "kurde"))], curses=True)
    assert len(found.mutes) == 1 and found.mutes[0] == (pytest.approx(0.98), pytest.approx(1.44))
    assert not found.captions


def test_mute_moves_with_the_cut_and_ignores_a_stretched_ending():
    found = plan(natural(), [words((115, 119, "kurwa."))], [(108, 112)], curses=True)
    assert found.mutes == ((pytest.approx(10.98), pytest.approx(12.54)),)


def test_curse_in_the_hook_is_muted_too():
    found = plan(with_hook(), [words((120.5, 121, "zajebiście")), []], curses=True)
    assert found.mutes == ((pytest.approx(0.48), pytest.approx(1.04)),)


def test_constants_agree():
    assert cut.PAUSE > 2 * cut.MARGIN
