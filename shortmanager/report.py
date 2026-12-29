"""Raport do wysłania, gdy coś nie działa. Bez kluczy, adresów i nazw folderów."""
import platform
import shutil
import time
from collections import Counter

from . import VERSION
from .delivery import folder_ready
from .store import hide_paths, scrub


def _when(at):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def _state(app):
    places, settings = app.places, app.settings
    ready, folder, look = places.work_disk_ready(), settings.get("render_folder"), app.view_template()
    yield f"Short Manager {VERSION}, raport z {_when(time.time())}"
    yield f"System: macOS {platform.mac_ver()[0]}, {platform.machine()}"
    yield f"Dysk z filmami: {f'podłączony, wolne {shutil.disk_usage(places.work).free / 1e9:.0f} GB' if ready else 'odłączony'}"
    yield f"Folder na rolki: {'nie wybrany' if not folder else 'dostępny' if folder_ready(folder) else 'niedostępny'}"
    yield f"Szablon: {'jest' if look['title'] else 'nie ma'}, brakuje: {', '.join(look['missing']) or 'niczego'}"
    names = {"captions": "napisy", "cut_silence": "wycinanie ciszy", "mute_curses": "wyciszanie przekleństw"}
    yield f"Włączone: {', '.join(name for key, name in names.items() if settings.get(key)) or 'nic'}"
    counts = {"Klucze Gemini": settings.get("gemini_keys"), "Zdjęcia": app.view_settings()["faces"], "Urządzenia": app.devices.all(),
              "Adresy powiadomień": settings.get("notify_targets")}
    yield ", ".join(f"{name}: {len(found)}" for name, found in counts.items())


def _queue(store):
    for film in store.films():
        reels = Counter(s["status"] for s in store.shorts(film["id"]))
        yield f"Film {film['id']} „{film['title']}”: {film['status']} {film['message']} {dict(reels) or ''}".rstrip()
        yield from (f"  Rolka „{s['title']}”: {s['message']}" for s in store.shorts(film["id"]) if s["message"])
    yield from (f"Pobieranie z {d['platform']}, {d['kind']} {d['lines']}: {d['status']} {d['message']}".rstrip() for d in store.downloads())
    yield from (f"Pomysły: {job['status']} {job['message']}".rstrip() for job in store.idea_jobs())


def _journal(store):
    for entry in store.journal():
        yield f"[{_when(entry['at'])}] {entry['area']}: {entry['what']}"
        yield from (f"  {text}" for text in (entry["why"], entry["todo"], *entry["details"].splitlines()) if text)


def build(app):
    parts = {"": _state(app), "KOLEJKA": _queue(app.store), "DZIENNIK": _journal(app.store)}
    text = "\n\n".join("\n".join(filter(None, (name, *(list(lines) or ["pusto"])))) for name, lines in parts.items()) + "\n"
    return hide_paths(scrub(text)).replace(app.places.disk_name, "[dysk]")
