"""Wytyczne do rolek z pliku Word: odczyt jako tekst, podmiana na nowe i powrót do poprzednich."""
import io
import os
import re
import xml.etree.ElementTree as ET
import zipfile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_TEXT = 20_000_000  # rozpakowana treść dokumentu


class BadGuidelines(Exception):
    """Z tego pliku nie da się wziąć wytycznych. Treść jest dla człowieka."""


def read(path):
    """Cały dokument jako tekst: nagłówki z „# ”, punkty z „- ”, wiersze tabel z „ | ”."""
    if not path.exists():
        raise BadGuidelines("Nie ma pliku z wytycznymi. Dodaj go w Ustawieniach.")
    return _parse(path.read_bytes())


def checklist(text):
    """Punkty spod nagłówka z checklistą."""
    points, inside = [], False
    for line in text.splitlines():
        if line.startswith("# "):
            inside = "checklist" in line.lower() or "lista kontrolna" in line.lower()
        elif inside and line.startswith("- "):
            points.append(line[2:])
    return points


def replace(places, data):
    """Nowy plik wchodzi dopiero wtedy, gdy da się go przeczytać. Dotychczasowy zostaje obok."""
    _parse(data)
    new = places.guidelines.with_suffix(".nowe")
    new.write_bytes(data)
    if places.guidelines.exists():
        os.replace(places.guidelines, places.guidelines_before)
    os.replace(new, places.guidelines)


def restore(places):
    """Zamienia obecne wytyczne z poprzednimi, więc drugie kliknięcie cofa pierwsze."""
    if not places.guidelines_before.exists():
        raise BadGuidelines("Nie ma poprzedniego pliku z wytycznymi.")
    aside = places.guidelines.with_suffix(".nowe")
    os.replace(places.guidelines_before, aside)
    if places.guidelines.exists():
        os.replace(places.guidelines, places.guidelines_before)
    os.replace(aside, places.guidelines)


def _parse(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as docx:
            if docx.getinfo("word/document.xml").file_size > MAX_TEXT:
                raise BadGuidelines("Ten dokument jest za duży.")
            body = ET.fromstring(docx.read("word/document.xml")).find(f"{W}body")
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as error:
        raise BadGuidelines("To nie jest dokument Word (.docx).") from error
    lines = [line for line in _lines(body if body is not None else ()) if line.strip("#-| ")]
    if not lines:
        raise BadGuidelines("W tym dokumencie nie ma tekstu.")
    return "\n".join(lines)


def _lines(node):
    for child in node:
        if child.tag == f"{W}p":
            yield _mark(child) + _text(child)
        elif child.tag == f"{W}tbl":
            for row in child.iter(f"{W}tr"):
                yield " | ".join(" ".join(filter(None, map(_text, cell.iter(f"{W}p")))) for cell in row.iter(f"{W}tc"))
        elif child.tag in (f"{W}sdt", f"{W}sdtContent"):  # pola wyboru i inne kontrolki
            yield from _lines(child)


def _text(node):
    return " ".join("".join(t.text or "" for t in node.iter(f"{W}t")).split())


def _mark(paragraph):
    style = paragraph.find(f"{W}pPr/{W}pStyle")
    name = style.get(f"{W}val", "") if style is not None else ""
    if re.match(r"(?i)heading|nag|title|tytu", name):  # w polskim Wordzie styl nazywa się „Nagwek1”
        return "# "
    if re.match(r"(?i)list|akapitzlist", name) or paragraph.find(f"{W}pPr/{W}numPr") is not None:
        return "- "
    return ""
