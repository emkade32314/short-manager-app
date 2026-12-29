"""Lista zmian: czytanie CHANGELOG.md i porównywanie numerów wersji."""
import re

from .places import PROGRAM


def _numbers(version):
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return found and tuple(map(int, found.groups()))


def newer(version, than):
    """Czy `version` jest nowsza. Wersje próbne i dziwne numery nigdy nie są."""
    return bool(_numbers(version)) and _numbers(version) > _numbers(than)


def points(text):
    """Punkty listy jako zwykłe zdania. Wcięty wiersz należy do punktu nad nim."""
    found = []
    for line in text.splitlines():
        if point := re.match(r"[-*] +(.+)", line):
            found.append(point[1].strip())
        elif found and re.match(r"\s+\S", line):
            found[-1] += f" {line.strip()}"
    return found


def read(text):
    """Wersje od najnowszej: [{"version", "date", "changes"}]."""
    parts = re.split(r"^## +(\d+\.\d+\.\d+)(?: +\(([\d-]+)\))? *$", text, flags=re.M)[1:]
    return [{"version": version, "date": date or "", "changes": points(body)} for version, date, body in zip(parts[::3], parts[1::3], parts[2::3])]


def history():
    file = PROGRAM / "CHANGELOG.md"
    return read(file.read_text(encoding="utf-8")) if file.exists() else []
