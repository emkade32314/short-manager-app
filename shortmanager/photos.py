"""Baza zdjęć Pateca: dodawanie i usuwanie w Ustawieniach."""
import hashlib
import subprocess
import tempfile
from pathlib import Path

from . import faces


class BadPhoto(Exception):
    """Tego zdjęcia nie da się użyć. Treść jest dla człowieka."""


def names(folder):
    return [p.name for p in faces.photos(folder)]


def find(folder, name):
    """Zdjęcie z bazy. Nazwa spoza listy nie prowadzi do żadnego pliku."""
    if name not in names(folder):
        raise BadPhoto("Tego zdjęcia nie ma już w bazie.")
    return Path(folder) / name


def remove(folder, name):
    find(folder, name).unlink()


def _tidy(source, out):
    """Dowolne zdjęcie (także HEIC z iPhone'a) jako zwykły, obrócony jak trzeba JPEG bez danych o miejscu."""
    return subprocess.run([faces.HELPER, "photo", str(source), str(out)], capture_output=True).returncode == 0


def add(folder, data, tidy=_tidy, detect=faces.detect_faces):
    """Dodaje zdjęcie, na którym widać jedną wyraźną twarz, i zwraca jego nazwę."""
    if len(names(folder)) >= faces.MAX_PHOTOS:
        raise BadPhoto(f"Baza mieści {faces.MAX_PHOTOS} zdjęcia. Usuń któreś, żeby dodać nowe.")
    with tempfile.TemporaryDirectory(dir=Path(folder).parent) as tmp:
        source, ready = Path(tmp) / "zdjecie", Path(tmp) / "gotowe.jpg"
        source.write_bytes(data)
        if not tidy(source, ready):
            raise BadPhoto("Tego pliku nie da się odczytać jako zdjęcia.")
        seen = [face for face in detect([ready])[0] if face["h"] >= faces.MIN_FACE]
        if not seen:
            raise BadPhoto("Na tym zdjęciu nie widać wyraźnie twarzy.")
        if len(seen) > 1:
            raise BadPhoto("Na tym zdjęciu jest kilka twarzy. Wytnij z niego samego Pateca.")
        name = f"zdjecie-{hashlib.sha256(data).hexdigest()[:12]}.jpg"
        ready.replace(Path(folder) / name)
    return name
