"""Plik, który da się podmienić, i jego poprzednia wersja obok."""
import os


def put(current, before, data):
    """Zapisuje sprawdzony już plik, a dotychczasowy odkłada na bok."""
    new = current.with_suffix(".nowy")
    new.write_bytes(data)
    if current.exists():
        os.replace(current, before)
    os.replace(new, current)


def back(current, before):
    """Zamienia obecny plik z poprzednim, więc drugie kliknięcie cofa pierwsze. False, gdy poprzedniego nie ma."""
    if not before.exists():
        return False
    aside = current.with_suffix(".nowy")
    os.replace(before, aside)
    if current.exists():
        os.replace(current, before)
    os.replace(aside, current)
    return True
