import json
import os
import stat
from pathlib import Path

from shortmanager.places import Places, volume_ready
from shortmanager.settings import Settings, import_from_old
from shortmanager.store import Store, scrub

KEY = "AIzaSyD" + "x" * 32


def old_program(tmp_path):
    old = tmp_path / "stary"
    (old / "patec_refs").mkdir(parents=True)
    (old / "presets").mkdir()
    for i in range(3):
        (old / "patec_refs" / f"ref_{i}.jpg").write_bytes(b"jpg%d" % i)
    (old / "patec_refs" / "opis.json").write_text("{}")
    (old / "presets" / "NOWY PATEC KLIPY.mogrt").write_bytes(b"szablon")
    (old / "config.json").write_text(json.dumps({"gemini_api_key": KEY, "render_export_folder": "/x/rolki"}))
    return old


def test_missing_disk_is_not_ready_and_never_created():
    places = Places(support=Path("/tmp/nieistotne"), work=Path("/Volumes/NieMaTakiegoDysku/x"))
    assert places.work_disk_ready() is False
    assert not Path("/Volumes/NieMaTakiegoDysku").exists()


def test_volume_ready_for_ordinary_folder(tmp_path):
    assert volume_ready(tmp_path) is True


def test_settings_file_is_private_and_public_view_hides_keys(places):
    s = Settings(places.settings_file)
    s.update({"gemini_keys": [KEY]})
    assert stat.S_IMODE(os.stat(places.settings_file).st_mode) == 0o600
    assert KEY not in json.dumps(s.public())
    assert s.public()["gemini_keys"] == {"count": 1, "tails": [KEY[-4:]]}
    assert Settings(places.settings_file).get("gemini_keys") == [KEY]


def test_unknown_setting_is_refused(places):
    s = Settings(places.settings_file)
    try:
        s.update({"nie_ma": 1})
    except KeyError:
        return
    raise AssertionError("nieznane ustawienie przeszło")


def test_import_takes_missing_things_only(places, tmp_path):
    old = old_program(tmp_path)
    s = Settings(places.settings_file)
    s.update({"render_folder": "/moj/wybor"})
    taken = import_from_old(s, places, old)
    assert s.get("render_folder") == "/moj/wybor"
    assert s.get("gemini_keys") == [KEY]
    assert sorted(p.name for p in places.faces.iterdir()) == ["ref_0.jpg", "ref_1.jpg", "ref_2.jpg"]
    assert places.template.read_bytes() == b"szablon"
    assert len(taken) == 3
    assert import_from_old(s, places, old) == []


def test_import_without_old_program(places, tmp_path):
    assert import_from_old(Settings(places.settings_file), places, tmp_path / "brak") == []


def test_same_film_is_added_once_and_state_survives(places, store):
    film, created = store.add_film("abc", "https://youtu.be/abc")
    assert created and film["status"] == "queued"
    assert store.add_film("abc", "https://www.youtube.com/watch?v=abc")[1] is False
    store.update_film("abc", moments=[{"title": "A"}], progress=0.5)
    store.add_shorts("abc", [{"title": "A", "start_s": 1.0, "end_s": 30.0}])
    again = Store(places.support / "stan.db")
    assert again.film("abc")["moments"] == [{"title": "A"}]
    short = again.shorts("abc")[0]
    again.update_short(short["id"], opening={"kind": "natural"}, status="done")
    assert again.short(short["id"])["opening"] == {"kind": "natural"}


def test_removed_film_takes_its_shorts(store):
    store.add_film("abc", "u")
    store.add_shorts("abc", [{"title": "A", "start_s": 0, "end_s": 30}])
    store.remove_film("abc")
    assert store.film("abc") is None and store.shorts("abc") == []


def test_journal_never_keeps_secrets(store):
    home = str(Path.home())
    store.log("Gemini", "Błąd", details=f"url?key={KEY} {home}/x ktos@example.com ghp_{'a' * 36}")
    entry = store.journal()[0]
    text = json.dumps(entry)
    for secret in (KEY, home, "ktos@example.com", "ghp_a"):
        assert secret not in text
    assert entry["what"] == "Błąd"


def test_scrub_plain_text_untouched():
    assert scrub("Zwykłe zdanie: 12:30, 50%") == "Zwykłe zdanie: 12:30, 50%"


def test_older_state_file_gets_new_columns_and_keeps_its_data(tmp_path):
    import sqlite3

    from shortmanager.store import Store
    file = tmp_path / "stan.db"
    old = Store(file)
    old.add_film("aaaaaaaaaaa", "https://youtu.be/aaaaaaaaaaa")
    old.add_shorts("aaaaaaaaaaa", [{"title": "STARA", "start_s": 1, "end_s": 40}])
    for column in ("speech", "length"):
        old._run(f"ALTER TABLE shorts DROP COLUMN {column}")
    assert "speech" not in [row[1] for row in sqlite3.connect(file).execute("PRAGMA table_info(shorts)")]
    for _ in range(2):  # drugi start niczego nie psuje
        short = Store(file).shorts("aaaaaaaaaaa")[0]
        assert short["title"] == "STARA" and short["speech"] is None and short["length"] is None
