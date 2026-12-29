"""Tytuł z prawdziwego szablonu MOGRT, renderowany przez After Effects w tle.

Szablon to projekt After Effects (plik RIFX) spakowany w środku .mogrt. Podmieniamy w nim tytuł i renderujemy jedną
klatkę, bo szablon się nie rusza. Trzy rzeczy, bez których After Effects oddaje stary tytuł:
  1. zapisany układ liter (blok /2 w btdk) trzeba usunąć, inaczej rysuje dawne litery,
  2. projekt musi się różnić liczbą, która wpływa na obraz, inaczej klatka przychodzi z pamięci podręcznej,
  3. folder na wynik musi być pusty, bo aerender nie nadpisuje plików.
"""
import hashlib
import io
import json
import os
import re
import signal
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import media, titles, versions
from .layout import HEIGHT, WIDTH

APPLICATIONS = Path("/Applications")
ADOBE_FONTS = Path.home() / "Library/Application Support/Adobe/CoreSync/plugins/livetype"
HELPER = str(Path(__file__).resolve().parent.parent / "bin" / "helper")
COMPOSITION = "Comp 1"
TIMEOUT = 240
ATTEMPTS = 3
# Efekty spoza After Effects: nazwa w projekcie -> (jak się nazywa, wzorzec pliku wtyczki)
PLUGINS = {"PEDG2": ("wtyczka Deep Glow 2", "DeepGlow2*"), "PEDG": ("wtyczka Deep Glow", "DeepGlow*")}
NUDGED = {b"ADBE Position", b"PEDG2-0017"}  # położenie tytułu i promień poświaty


class TemplateError(Exception):
    """Szablonu nie da się odczytać albo After Effects go nie wyrenderował."""


def _escape(text):
    return re.sub(rb"([\\()])", rb"\\\1", text.encode("utf-16-be"))


class Template:
    def __init__(self, path):
        try:
            with zipfile.ZipFile(path) as capsule:
                definition = json.loads(capsule.read("definition.json"))
                with zipfile.ZipFile(io.BytesIO(capsule.read("project.aegraphic"))) as graphic:
                    name = next(n for n in graphic.namelist() if n.endswith(".aep"))
                    self.project = graphic.read(name)
            control = next(c for c in definition["clientControls"] if (c.get("value") or {}).get("strDB"))
            self.default_title = control["value"]["strDB"][0]["str"]
            self.font = control.get("fonteditinfo", {}).get("fontEditValue", "")
            self.effects = definition.get("usedEffects", [])
        except (OSError, KeyError, ValueError, StopIteration, zipfile.BadZipFile) as error:
            raise TemplateError("Tego szablonu nie da się odczytać. Potrzebny jest plik .mogrt z After Effects z polem na tytuł.") from error

    def project_with(self, title, scale=1):
        """Projekt After Effects z innym tytułem i wielkością liter. Ten sam tytuł daje plik identyczny co do bajtu."""
        size = struct.unpack(">I", self.project[4:8])[0]
        changes = _Changes(self.default_title, title, scale)
        body = changes.rebuild(self.project, 12, 8 + size)
        if title != self.default_title and not (changes.texts and changes.nudges):
            raise TemplateError("W szablonie nie ma tytułu, który da się podmienić.")
        return b"RIFX" + struct.pack(">I", len(body) + 4) + self.project[8:12] + body + self.project[8 + size:]


class _Changes:
    """Przepisuje drzewo bloków. Rozmiary liczą się od nowa, więc tytuł może mieć dowolną długość."""

    def __init__(self, old, new, scale):
        self.old, self.new, self.scale = old, new, scale
        self.step = int.from_bytes(hashlib.md5(new.encode()).digest()[:3], "big") / 2**24 * 1e-3 or 1e-4
        self.texts = self.nudges = 0
        self.in_title_layer = False

    def rebuild(self, data, start, end):
        out, name = bytearray(), b""
        while start + 8 <= end:
            kind, size = data[start:start + 4], struct.unpack(">I", data[start + 4:start + 8])[0]
            content, group = data[start + 8:start + 8 + size], data[start + 8:start + 12]
            if kind == b"tdmn":
                name = content.rstrip(b"\0")
            elif kind == b"Utf8" and content == self.old.encode():
                content = self.new.encode()
            elif kind == b"LIST" and group == b"btdk":
                content = self._text(content)
            elif kind == b"LIST" and group == b"Layr":
                self.in_title_layer = _escape(self.old) in content
                content = group + self.rebuild(data, start + 12, start + 8 + size)
                self.in_title_layer = False
            elif kind == b"LIST" and group == b"tdbs" and name in NUDGED and self.in_title_layer and self.old != self.new:
                content = self._nudge(content)
            elif kind == b"LIST":
                content = group + self.rebuild(data, start + 12, start + 8 + size)
            out += kind + struct.pack(">I", len(content)) + content + (b"\0" if len(content) % 2 else b"")
            start += 8 + size + size % 2
        return bytes(out)

    def _text(self, block):
        old = _escape(self.old)
        if old not in block or self.old == self.new:
            return block
        self.texts += 1
        head, tail = block.split(old, 1)
        tail = tail.replace(b"/1 %d >>" % (len(self.old) + 1), b"/1 %d >>" % (len(self.new) + 1))
        if self.scale != 1:
            tail, resized = re.subn(rb"(/6 << /0 \d+ /1 )([\d.]+)( /2 (?:true|false))",
                                    lambda m: m[1] + b"%.5f" % (float(m[2]) * self.scale) + m[3], tail)
            if not resized:
                raise TemplateError("W szablonie nie ma wielkości liter tytułu, którą da się zmienić.")
        return head + _escape(self.new) + _without_layout(tail)

    def _nudge(self, content):
        at = content.index(b"cdat") + 8
        self.nudges += 1
        return content[:at] + struct.pack(">d", struct.unpack(">d", content[at:at + 8])[0] + self.step) + content[at + 8:]


def _without_layout(block):
    """Opróżnia zapisany układ liter, żeby After Effects złożył tytuł od nowa."""
    start = block.find(b"/2 [ << /99 /PC")
    if start < 0:
        return block
    depth, at = 0, start + 3
    while True:
        sign = block[at:at + 1]
        if sign == b"(":  # tekst w nawiasach może zawierać własne nawiasy kwadratowe
            at = re.compile(rb"\((?:\\.|[^\\)])*\)", re.S).match(block, at).end()
            continue
        depth += {b"[": 1, b"]": -1}.get(sign, 0)
        at += 1
        if depth == 0:
            return block[:start] + b"/2 [ ]" + block[at:]


def replace(places, data):
    """Nowy szablon wchodzi dopiero wtedy, gdy da się w nim zmienić tytuł. Dotychczasowy zostaje obok."""
    found = Template(io.BytesIO(data))
    if COMPOSITION.encode() not in found.project:
        raise TemplateError(f"W tym szablonie nie ma kompozycji „{COMPOSITION}”.")
    found.project_with("PRÓBA")
    versions.put(places.template, places.template_before, data)


def restore(places):
    if not versions.back(places.template, places.template_before):
        raise TemplateError("Nie ma poprzedniego szablonu.")


# --- After Effects -------------------------------------------------------------------------------------------------

def aerender(applications=APPLICATIONS):
    """Program renderujący z najnowszego After Effects albo None."""
    return max(Path(applications).glob("Adobe After Effects */aerender"), default=None)


def font_found(name):
    done = subprocess.run([HELPER, "font", name, str(ADOBE_FONTS)], capture_output=True, text=True)
    return done.returncode == 0 and json.loads(done.stdout)["found"]


def missing(template, applications=APPLICATIONS, font_found=font_found):
    """Czego brakuje na tym Macu, żeby szablon wyszedł taki, jaki ma być."""
    program = aerender(applications)
    if not program:
        return ["After Effects"]
    lacking = []
    for effect in template.effects:
        label, pattern = PLUGINS.get(effect, (None, None))
        folders = (program.parent / "Plug-ins", Path("/Library/Application Support/Adobe/Common/Plug-ins"))
        if label and not any(next(folder.rglob(pattern), None) for folder in folders if folder.is_dir()):
            lacking.append(label)
    if template.font and not font_found(template.font):
        lacking.append(f"czcionka {template.font}")
    return lacking


def _frame(project, folder):
    """Renderuje pierwszą klatkę projektu do pliku TIFF z przezroczystością.

    After Effects czasem pada przy starcie (jego własna wtyczka Camera Raw), a to samo zlecenie przechodzi za drugim razem.
    """
    program = aerender()
    if not program:
        raise TemplateError("Brakuje: After Effects.")
    for _ in range(ATTEMPTS):
        picture, reason = _run(program, project, Path(tempfile.mkdtemp(prefix="tytul_", dir=folder)))
        if picture:
            return picture
    raise TemplateError(f"After Effects nie zrobił tytułu: {reason}")


def _run(program, project, folder):
    """Jedno uruchomienie After Effects w nowym folderze: (klatka albo None, powód)."""
    source = folder / "tytul.aep"
    source.write_bytes(project)
    process = subprocess.Popen([str(program), "-project", str(source), "-comp", COMPOSITION, "-OMtemplate", "TIFF Sequence with Alpha",
                                "-output", str(folder / "klatka_[####].tif"), "-s", "0", "-e", "0", "-sound", "OFF"],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    try:
        log = process.communicate(timeout=TIMEOUT)[0]
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise TemplateError("After Effects nie odpowiedział przez 4 minuty.") from None
    picture = next(folder.glob("klatka_*.tif"), None)
    if picture and process.returncode == 0:
        return picture, None
    reason = re.findall(r"(?:aerender Error|After Effects error): *(.+)", log)
    return None, reason[-1] if reason else log.strip()[-300:] or f"kod {process.returncode}"


def _fingerprint(picture):
    done = subprocess.run([media.FFMPEG, "-v", "error", "-i", str(picture), "-f", "md5", "-"], capture_output=True, text=True)
    if done.returncode:
        raise TemplateError("After Effects oddał uszkodzoną klatkę.")
    return done.stdout.strip()


def render(template, title, folder, reference_file):
    """Klatka szablonu z tytułem, gotowa do nałożenia na film (kolory już przemnożone przez przezroczystość).

    Klatka identyczna jak z tytułem domyślnym oznacza, że podmiana nie zadziałała, więc jest błędem.
    """
    reference_file, key = Path(reference_file), hashlib.md5(template.project).hexdigest()
    try:
        reference = json.loads(reference_file.read_text())[key]
    except (OSError, ValueError, KeyError):
        reference = _fingerprint(_frame(template.project, folder))
        reference_file.write_text(json.dumps({key: reference}))
    picture = _frame(template.project_with(*titles.fit(title)), folder)
    width, height = media.picture_size(picture)
    if (width, height) != (WIDTH, HEIGHT):
        raise TemplateError(f"Szablon ma rozmiar {width}×{height}, a rolka {WIDTH}×{HEIGHT}.")
    if _fingerprint(picture) == reference:
        raise TemplateError("After Effects narysował stary tytuł zamiast nowego.")
    return picture
