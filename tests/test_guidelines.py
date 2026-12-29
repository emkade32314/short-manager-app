import io
import zipfile

import pytest

from shortmanager import guidelines

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def paragraph(text, style="", numbered=False):
    look = (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:numPr/>" if numbered else "")
    halves = text[:3], text[3:]  # Word dzieli zdania na kawałki, gdzie chce
    return f"<w:p><w:pPr>{look}</w:pPr>" + "".join(f'<w:r><w:t xml:space="preserve">{h}</w:t></w:r>' for h in halves) + "</w:p>"


def docx(*blocks):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{"".join(blocks)}</w:body></w:document>')
    return out.getvalue()


TABLE = "<w:tbl>" + "".join("<w:tr>" + "".join("<w:tc>" + "".join(map(paragraph, c.split("/"))) + "</w:tc>" for c in row) + "</w:tr>"
                            for row in (("Format", "Dlaczego"), ("Wyścig", "Widz chce/znać wynik"))) + "</w:tbl>"
SAMPLE = docx(paragraph("Zasady na próbę", "Heading1"), paragraph("Zwykłe zdanie."), TABLE, paragraph("Punkt z zasad", "ListParagraph"),
              paragraph("Checklista przed publikacją", "Nagwek2"), paragraph("Każde nie to poprawka."),
              paragraph("Pierwszy kadr pokazuje akcję?", "ListParagraph"),
              f"<w:sdt><w:sdtContent>{paragraph('Koniec spełnia obietnicę?', numbered=True)}</w:sdtContent></w:sdt>",
              paragraph("Dodatek", "Heading2"), paragraph("Nie z checklisty", "ListParagraph"))


@pytest.fixture
def file(places):
    places.guidelines.write_bytes(SAMPLE)
    return places.guidelines


def test_document_becomes_plain_text(file):
    assert guidelines.read(file).splitlines() == [
        "# Zasady na próbę", "Zwykłe zdanie.", "Format | Dlaczego", "Wyścig | Widz chce znać wynik", "- Punkt z zasad",
        "# Checklista przed publikacją", "Każde nie to poprawka.", "- Pierwszy kadr pokazuje akcję?", "- Koniec spełnia obietnicę?",
        "# Dodatek", "- Nie z checklisty"]


def test_checklist_has_only_its_own_points(file):
    assert guidelines.checklist(guidelines.read(file)) == ["Pierwszy kadr pokazuje akcję?", "Koniec spełnia obietnicę?"]
    assert guidelines.checklist("# Zasady\n- punkt") == []


@pytest.mark.parametrize("data", [b"", b"to nie jest Word", docx(), docx(paragraph("   "))], ids=["puste", "tekst", "bez treści", "same odstępy"])
def test_bad_file_changes_nothing(places, file, data):
    with pytest.raises(guidelines.BadGuidelines):
        guidelines.replace(places, data)
    assert file.read_bytes() == SAMPLE and not places.guidelines_before.exists()
    assert [p.name for p in places.support.iterdir() if "wytyczne" in p.name] == [file.name]


def test_new_file_keeps_the_previous_one(places, file):
    new = docx(paragraph("Nowe zasady"))
    guidelines.replace(places, new)
    assert guidelines.read(file) == "Nowe zasady" and places.guidelines_before.read_bytes() == SAMPLE
    guidelines.restore(places)
    assert file.read_bytes() == SAMPLE and places.guidelines_before.read_bytes() == new
    guidelines.restore(places)
    assert file.read_bytes() == new


def test_first_file_and_nothing_to_restore(places):
    with pytest.raises(guidelines.BadGuidelines):
        guidelines.read(places.guidelines)
    with pytest.raises(guidelines.BadGuidelines):
        guidelines.restore(places)
    guidelines.replace(places, SAMPLE)
    assert guidelines.read(places.guidelines) and not places.guidelines_before.exists()
