import io
import json
import struct
import zipfile

import pytest

from shortmanager import template
from shortmanager.template import Template

OLD = "STARY (TYTUŁ) COŚ"


def chunk(kind, data):
    return kind + struct.pack(">I", len(data)) + data + (b"\0" if len(data) % 2 else b"")


def group(kind, *children):
    return chunk(b"LIST", kind + b"".join(children))


def number(name, value):
    return chunk(b"tdmn", name.ljust(40, b"\0")) + group(b"tdbs", chunk(b"tdb4", b"x" * 8), chunk(b"cdat", struct.pack(">3d", value, 5.0, 0.0)))


def text_block(title):
    raw = title.encode("utf-16-be")
    for sign in (b"\\", b"(", b")"):
        raw = raw.replace(sign, b"\\" + sign)
    size = len(title) + 1
    return (b"<< /0 (\xfe\xff" + raw + b"\0\r) /5 [ << /1 %d >> ] /6 << /0 [ << /0 << /6 << /0 1 /1 200.50001 /2 true >> >> >> ] >> >> /1 << /0 [ << /0 0 >> ] "
            b"/2 [ << /99 /PC /6 [ << /0 [ 13 3 (a\\)b) ] >> ] >> ] >>" % size)


def project(title=OLD):
    layer = group(b"Layr", chunk(b"ldta", b"dane"), chunk(b"Utf8", "Tytuł".encode()),
                  group(b"tdgp", group(b"btds", chunk(b"LIST", b"btdk" + text_block(title))), number(b"ADBE Position", 1000.0), number(b"PEDG2-0017", 132.0)))
    other = group(b"Layr", chunk(b"ldta", b"dane2"), group(b"tdgp", number(b"ADBE Position", 700.0)))
    body = b"Egg!" + chunk(b"head", b"abc") + group(b"Fold", layer, other) + chunk(b"Utf8", title.encode()) + chunk(b"Utf8", b"Comp 1") + b"ogon po blokach"
    size = len(body) - len(b"ogon po blokach")
    return b"RIFX" + struct.pack(">I", size) + body


@pytest.fixture
def mogrt(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("Untitled Project.aep", project())
    path = tmp_path / "szablon.mogrt"
    definition = {"clientControls": [{"uiName": {"strDB": [{"str": "Tytuł"}]}, "value": {"strDB": [{"str": OLD}]},
                                      "fonteditinfo": {"fontEditValue": "Veneer-Regular"}}], "usedEffects": ["PEDG2"]}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("definition.json", json.dumps(definition))
        z.writestr("project.aegraphic", inner.getvalue())
    return path


def sizes_are_right(data):
    """Przechodzi całe drzewo bloków. Zły rozmiar gdziekolwiek kończy się wyjątkiem albo złym końcem."""
    def walk(start, end):
        while start < end:
            kind, size = data[start:start + 4], struct.unpack(">I", data[start + 4:start + 8])[0]
            assert start + 8 + size <= end
            if kind == b"LIST" and data[start + 8:start + 12] != b"btdk":
                walk(start + 12, start + 8 + size)
            start += 8 + size + size % 2
        assert start == end
    walk(12, 8 + struct.unpack(">I", data[4:8])[0])
    return True


def test_reads_what_is_in_the_template(mogrt):
    t = Template(mogrt)
    assert (t.default_title, t.font, t.effects) == (OLD, "Veneer-Regular", ["PEDG2"])


def test_same_title_gives_identical_project(mogrt):
    assert Template(mogrt).project_with(OLD) == project()


@pytest.mark.parametrize("title", ["NOWY", "ZAŻÓŁĆ GĘŚLĄ JAŹŃ I DUŻO DŁUŻSZY (TYTUŁ) \\ NIŻ POPRZEDNI", "A"])
def test_new_title_everywhere_and_tree_intact(mogrt, title):
    data = Template(mogrt).project_with(title)
    assert sizes_are_right(data) and data.endswith(b"ogon po blokach")
    assert OLD.encode() not in data and "STARY".encode("utf-16-be") not in data
    assert title.encode() in data
    assert b"/1 %d >>" % (len(title) + 1) in data


def test_letter_size_changes_only_when_asked(mogrt):
    t = Template(mogrt)
    assert b"/1 200.50001 /2 true" in t.project_with("NOWY")
    smaller = t.project_with("NOWY", scale=0.5)
    assert b"/1 100.25" in smaller and b"200.50001" not in smaller and sizes_are_right(smaller)


def test_saved_letter_layout_is_gone(mogrt):
    data = Template(mogrt).project_with("NOWY")
    assert b"/PC" not in data and b"/2 [ ]" in data


def test_each_title_moves_the_layer_by_its_own_invisible_step(mogrt):
    def positions(data):
        found, at = [], 0
        while (at := data.find(b"cdat", at)) >= 0:
            found.append(struct.unpack(">d", data[at + 8:at + 16])[0])
            at += 4
        return found
    t = Template(mogrt)
    a, b = positions(t.project_with("PIERWSZY")), positions(t.project_with("DRUGI"))
    assert a[0] != b[0] and a[1] != b[1]
    assert abs(a[0] - 1000) < 0.001 and abs(a[1] - 132) < 0.001
    assert a[2] == b[2] == 700.0  # inne warstwy bez zmian


def test_file_that_is_not_a_template(tmp_path):
    bad = tmp_path / "x.mogrt"
    bad.write_bytes(b"nie zip")
    with pytest.raises(template.TemplateError):
        Template(bad)


def test_missing_parts_are_named(mogrt, tmp_path):
    empty = tmp_path / "Aplikacje"
    empty.mkdir()
    assert template.missing(Template(mogrt), applications=empty, font_found=lambda name: True) == ["After Effects"]
    ae = empty / "Adobe After Effects 2026"
    (ae / "Plug-ins/Effects").mkdir(parents=True)
    (ae / "aerender").write_text("")
    assert template.missing(Template(mogrt), applications=empty, font_found=lambda name: False) == ["wtyczka Deep Glow 2", "czcionka Veneer-Regular"]
    (ae / "Plug-ins/Effects/DeepGlow2.plugin").mkdir()
    assert template.missing(Template(mogrt), applications=empty, font_found=lambda name: True) == []


def test_newest_after_effects_is_used(tmp_path):
    for year in (2025, 2026):
        (tmp_path / f"Adobe After Effects {year}").mkdir()
        (tmp_path / f"Adobe After Effects {year}/aerender").write_text("")
    (tmp_path / "Adobe After Effects 2027").mkdir()  # w trakcie instalacji folder jest pusty
    assert template.aerender(tmp_path).parent.name == "Adobe After Effects 2026"


@pytest.fixture
def after_effects(tmp_path, monkeypatch):
    """Udaje aerender. Zwraca funkcję, która ustala, ile pierwszych uruchomień ma paść."""
    program, runs = tmp_path / "aerender", tmp_path / "ile"
    monkeypatch.setattr(template, "aerender", lambda applications=None: program)

    def crashes(times, message="Abort trap: 6"):
        program.write_text(f"""#!/bin/sh
echo x >> '{runs}'
[ $(wc -l < '{runs}') -le {times} ] && echo 'aerender Error: {message}' && exit 134
while [ "$1" != "-output" ]; do shift; done
echo klatka > "$(dirname "$2")/klatka_0000.tif"
""")
        program.chmod(0o755)
        return lambda: len(runs.read_text().split())
    return crashes


def test_crashed_after_effects_is_started_again(after_effects, tmp_path):
    runs = after_effects(1)
    assert template._frame(b"projekt", tmp_path).read_text() == "klatka\n"
    assert runs() == 2


def test_lasting_failure_says_why(after_effects, tmp_path):
    runs = after_effects(99, message="brak miejsca")
    with pytest.raises(template.TemplateError, match="brak miejsca"):
        template._frame(b"projekt", tmp_path)
    assert runs() == 3


# --- podmiana szablonu ---

def test_new_template_goes_in_only_when_it_can_take_a_title(places, mogrt):
    good = mogrt.read_bytes()
    template.replace(places, good)
    with pytest.raises(template.TemplateError):
        template.replace(places, b"nie szablon")
    assert places.template.read_bytes() == good and not places.template_before.exists()
    template.replace(places, good + b"")
    assert places.template_before.exists()
    template.restore(places)
    assert places.template.exists() and places.template_before.exists()


def test_template_without_the_right_composition_is_refused(places, mogrt, monkeypatch):
    monkeypatch.setattr(template, "COMPOSITION", "Inna")
    with pytest.raises(template.TemplateError, match="Inna"):
        template.replace(places, mogrt.read_bytes())
    assert not places.template.exists()


def test_restore_without_a_previous_template(places):
    with pytest.raises(template.TemplateError, match="poprzedniego"):
        template.restore(places)


@pytest.mark.parametrize("size, fine", [("2160x3840", True), ("1080x1920", False)])
def test_frame_must_have_the_size_of_a_reel(mogrt, tmp_path, monkeypatch, size, fine):
    from shortmanager import media
    pictures = iter(("red", "blue"))

    def frame(project, folder):
        out = tmp_path / f"{next(pictures)}.tif"
        media.run_ffmpeg(["-f", "lavfi", "-i", f"color={out.stem}:s={size}", "-frames:v", "1", str(out)])
        return out
    monkeypatch.setattr(template, "_frame", frame)
    if fine:
        assert template.render(Template(mogrt), "NOWY", tmp_path, tmp_path / "wzor.json").name == "blue.tif"
    else:
        with pytest.raises(template.TemplateError, match="2160"):
            template.render(Template(mogrt), "NOWY", tmp_path, tmp_path / "wzor.json")
