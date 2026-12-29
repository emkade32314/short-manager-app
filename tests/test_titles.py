import pytest

from shortmanager import titles


def lines(text):
    return [line.replace("\u00a0", " ") for line in titles.fit(text)[0].split(" ")]


def test_risky_words_are_masked():
    masked = titles.censor("ZABÓJSTWO W TUNELU")
    assert "*" in masked and masked.endswith("W TUNELU") and masked[0] == "Z"
    assert titles.censor("KREW NA ŚNIEGU").startswith("KR*")


def test_innocent_words_stay():
    for text in ("REKIN PŁYNIE PROSTO NA MNIE!", "ZABRALI NAM PASZPORTY???", "TO KOŃCZY SIĘ ŹLE", "SPADAMY W PRZEPAŚĆ"):
        assert titles.censor(text) == text


def test_censoring_twice_changes_nothing():
    once = titles.censor("ZABÓJSTWO I NARKOTYKI")
    assert titles.censor(once) == once


def test_lines_are_balanced():
    assert lines("REKIN PŁYNIE PROSTO NA MNIE!") == ["REKIN PŁYNIE", "PROSTO NA MNIE!"]


def test_short_title_is_one_line():
    assert lines("NIE WIERZĘ!") == ["NIE WIERZĘ!"]


def test_part_goes_to_last_line():
    assert lines("OCHRONA CHCIAŁA NAS WYRZUCIĆ! PART 1")[-1].endswith("PART 1")


def test_no_line_is_too_wide():
    for text in ("ZABRALI NAM PASZPORTY???", "TEN BŁĄD MÓGŁ NAS ZABIĆ NA SAMYM SZCZYCIE GÓRY", "NOC"):
        size = titles.fit(text)[1]
        assert all(len(line) * size <= titles.MAX_LINE + 0.01 for line in lines(text))


def test_one_huge_word_survives():
    assert lines("KONSTANTYNOPOLITAŃCZYKOWIANECZKA") == ["KONSTANTYNOPOLITAŃCZYKOWIANECZKA"]


@pytest.mark.parametrize("title, name", [
    ("KR*W: CO?/", "KR-W CO"), ("ZAB**STWO!", "ZAB-STWO!"), ("...", "rolka"), ('A "B" <C>|D', "A B C D"), ("  A\n B ", "A B"),
])
def test_file_name(title, name):
    assert titles.file_name(title) == name


def test_file_name_is_not_too_long():
    assert len(titles.file_name("ŻÓŁĆ " * 60).encode()) <= 200


@pytest.mark.parametrize("title, lines, scale", [
    ("MUSIAŁEM ZAWRÓCIĆ", 1, 1),
    ("ZABRALI NAM PASZPORTY NA GRANICY", 2, 1),
    ("NIKT NIE WIEDZIAŁ, CO JEST ZA TYMI DRZWIAMI W GÓRACH!!!", 2, 0.8),
    ("CIEMNO I CORAZ CIAŚNIEJ, A NA DOLE CZEKAŁO COŚ ZUPEŁNIE INNEGO PART 1", 3, 0.66)])
def test_long_title_gets_smaller_letters_instead_of_covering_the_film(title, lines, scale):
    text, size = titles.fit(title)
    parts = text.split(" ")
    assert text.replace(titles.NBSP, " ") == title and len(parts) == lines
    assert size == pytest.approx(scale, abs=0.03)
    assert max(map(len, parts)) * size <= titles.MAX_LINE + 0.01 and lines * size <= 2.01


def test_one_very_long_word_still_fits():
    text, size = titles.fit("X" * 40)
    assert text == "X" * 40 and size == pytest.approx(22 / 40)


@pytest.mark.parametrize("word", ["kurwa", "Kurwa,", "wkurwiony", "zajebiście!", "przejebane", "jebać", "opierdol", "wypierdalaj", "wyjebała", "zajebista.", "chuj", "chujowy",
                                  "dupa", "w dupę", "gówno", "pizda", "k***a", "kur**", "FUCK"])
def test_curses(word):
    assert titles.is_curse(word) and "*" in titles.censor(word)


@pytest.mark.parametrize("word", ["kurde", "pierdoły.", "pierdziel", "krew", "Hubert", "zabić", "narkotyki", "seks", "kura", "jebel", "pierwszy", "duch", "***", "dupleks", "cipher"])
def test_not_curses(word):
    assert not titles.is_curse(word)
