"""Ustawienia programu w jednym pliku, czytelnym tylko dla właściciela."""
import json
import os
import shutil
import threading
from pathlib import Path

from . import notify

DEFAULTS = {
    "work_folder": "",    # filmy i pliki robocze
    "render_folder": "",
    "downloads_folder": "",  # puste = „pobrane” na dysku z filmami
    "gemini_keys": [],
    "shorts_models": [],  # puste = kolejność domyślna z gemini.py
    "ideas_models": [],
    "notify_targets": [],  # adresy ntfy i Bark
    "captions": False,     # napisy na shortach
    "cut_silence": False,
    "mute_curses": False,
}
SPEECH = ("captions", "cut_silence", "mute_curses")  # do każdego z nich potrzebne są słowa z rolki
SECRETS = {"gemini_keys", "notify_targets"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}


class Settings:
    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data = {}
        if self.path.exists():
            self._data = json.loads(self.path.read_text(encoding="utf-8"))

    def get(self, key):
        default = DEFAULTS[key]
        with self._lock:
            value = self._data.get(key, default)
        return list(value) if isinstance(default, list) else value

    def was_set(self, key):
        """Czy ktoś to już ustawił, choćby na puste."""
        with self._lock:
            return key in self._data

    def update(self, changes):
        for key in changes:
            if key not in DEFAULTS:
                raise KeyError(f"Nieznane ustawienie: {key}")
        with self._lock:
            self._data.update(changes)
            self._save()

    def public(self):
        """Ustawienia dla ekranu. Kluczy nie da się z tego odczytać."""
        view = {key: self.get(key) for key in DEFAULTS}
        for key in SECRETS:
            view[key] = {"count": len(view[key]), "tails": [k[-4:] for k in view[key]]}
        return view

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)


def import_from_old(settings, places, old_dir):
    """Przejmuje ze starego programu to, czego tu jeszcze brakuje. Stary folder tylko czyta."""
    old, taken = Path(old_dir), []
    try:
        config = json.loads((old / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    if config.get("gemini_api_key") and not settings.was_set("gemini_keys"):
        settings.update({"gemini_keys": [config["gemini_api_key"].strip()]})
        taken.append("klucz Gemini")
    if config.get("notify_enabled") and not settings.was_set("notify_targets"):
        found = []
        for typed in (config.get("ntfy_topic") and f"{config.get('ntfy_server') or 'https://ntfy.sh'}/{config['ntfy_topic']}", config.get("bark_url")):
            try:
                found += [notify.address(typed)] if typed else []
            except notify.BadAddress:
                continue
        settings.update({"notify_targets": found})
        taken += ["powiadomienia"] if found else []
    if config.get("render_export_folder") and not settings.get("render_folder"):
        settings.update({"render_folder": config["render_export_folder"]})
        taken.append("folder na rolki")

    if not any(places.faces.iterdir()):
        photos = []
        for folder in (old / "patec_refs", old / "static/assets/patec_refs"):
            if folder.is_dir():
                photos = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGES and not p.name.startswith("."))
            if photos:
                break
        for photo in photos:
            shutil.copyfile(photo, places.faces / photo.name)
        if photos:
            taken.append(f"zdjęcia Pateca: {len(photos)}")

    template = old / "presets/NOWY PATEC KLIPY.mogrt"
    if template.exists() and not places.template.exists():
        shutil.copyfile(template, places.template)
        taken.append("szablon")
    return taken
