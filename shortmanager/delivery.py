"""Zapis gotowych plików w folderze użytkownika."""
import os
import shutil
from pathlib import Path

from . import titles
from .places import volume_ready


class FolderUnavailable(Exception):
    """Folder użytkownika jest teraz niedostępny. Plik zostaje na dysku roboczym."""


def folder_ready(folder):
    return bool(folder) and volume_ready(folder) and Path(folder).is_dir()


def deliver(file, folder, title):
    """Przenosi gotowy plik do folderu użytkownika i zwraca nową ścieżkę. Zajęta nazwa dostaje numer, nic nie jest nadpisywane."""
    if not folder_ready(folder):
        raise FolderUnavailable("Folder docelowy jest niedostępny.")
    file, folder = Path(file), Path(folder)
    name = titles.file_name(title)
    part = folder / f".{file.stem}.part"
    try:
        _copy(file, part)
        if part.stat().st_size != file.stat().st_size:
            raise OSError("niepełna kopia")
        number = 1
        while (target := folder / f"{name}{f' ({number})' if number > 1 else ''}{file.suffix}").exists():
            number += 1
        part.rename(target)
    except OSError as error:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise FolderUnavailable(f"Zapis do folderu się nie udał: {error.strerror or error}") from error
    file.unlink()
    return target


def _copy(source, target):
    with open(source, "rb") as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
        dst.flush()
        os.fsync(dst.fileno())
