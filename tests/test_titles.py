import pytest

from shortmanager import titles


def lines(text):
    return [line.replace("\u00a0", " ") for line in titles.balance(text).split(" ")]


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
    for text in ("GĘŚLĄ JAŹŃ ŻÓŁĆ I JESZCZE DŁUŻSZY TYTUŁ NA TRZY LINIE", "A B C D E F G H I J K L M N O P R S T U W"):
        assert all(len(line) <= 22 for line in lines(text))


def test_one_huge_word_survives():
    assert lines("KONSTANTYNOPOLITAŃCZYKOWIANECZKA") == ["KONSTANTYNOPOLITAŃCZYKOWIANECZKA"]


@pytest.mark.parametrize("title, name", [
    ("KR*W: CO?/", "KR-W CO"), ("ZAB**STWO!", "ZAB-STWO!"), ("...", "rolka"), ('A "B" <C>|D', "A B C D"), ("  A\n B ", "A B"),
])
def test_file_name(title, name):
    assert titles.file_name(title) == name


def test_file_name_is_not_too_long():
    assert len(titles.file_name("ŻÓŁĆ " * 60).encode()) <= 200
