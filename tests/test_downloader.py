import time

import pytest

from shortmanager import downloader, links, media, youtube
from shortmanager.downloader import Downloader
from shortmanager.links import Found, Variant
from shortmanager.settings import Settings

URL = "https://www.tiktok.com/@ktos/video/6742501081818877190"
FILM = {"id": "f", "duration": 60, "formats": []}


class World:
    """Platforma na niby. Reszta (baza, foldery, kolejność kroków) jest prawdziwa."""

    def __init__(self, places, store, monkeypatch):
        self.places, self.store, self.now, self.online = places, store, 1000.0, True
        self.found, self.errors, self.fetched, self.during = Found("TikTok", "Śmieszny film", "ktos", 60, "https://x/m.jpg", [FILM]), [], [], None
        self.settings = Settings(places.settings_file)
        self.d = Downloader(places, self.settings, store, online=lambda: self.online, clock=lambda: self.now)
        monkeypatch.setattr(links, "inspect", self.inspect)
        monkeypatch.setattr(links, "thumbnail", lambda url: "data:image/jpeg;base64,AA")
        monkeypatch.setattr(links, "variants", lambda platform, film: [Variant(2160, 60, ("a",), True, 900, 3), Variant(1080, 30, ("b",), False, 300, 0)])
        monkeypatch.setattr(links, "sound", lambda platform, film: Variant(0, 0, ("c",), False, 10, 0))
        monkeypatch.setattr(downloader.fetch, "fetch", self.fetch)

    def inspect(self, text):
        links.recognise(text)
        if isinstance(self.found, Exception):
            raise self.found
        return self.found

    def fetch(self, platform, film, kind, lines, folder, progress, stage):
        self.fetched.append((film["id"], kind, lines))
        (folder / "zrodlo.mkv.part").write_bytes(b"x")
        progress(0.5)
        if self.during:
            self.during()
        if self.errors and (error := self.errors.pop(0)):
            raise error
        stage("converting")
        progress(0.7)
        out = folder / f"gotowe.{kind}"
        out.write_bytes(f"{film['id']}-{kind}-{lines}".encode())
        return out

    def run(self, steps=20):
        while steps and self.d.tick():
            steps -= 1

    @property
    def job(self):
        return self.store.downloads()[0]

    def names(self):
        return sorted(p.name for p in self.places.downloads.iterdir())


@pytest.fixture
def w(places, store, monkeypatch):
    return World(places, store, monkeypatch)


# --- sprawdzenie linku ---

def test_card_shows_what_can_be_chosen(w):
    card = w.d.look(URL)
    assert (card["platform"], card["title"], card["author"], card["duration"], card["count"], card["sound"]) == ("TikTok", "Śmieszny film", "ktos", 60, 1, True)
    assert card["qualities"] == [{"lines": 2160, "smooth": True, "size": 900, "converts": True, "minutes": 3}, {"lines": 1080, "smooth": False, "size": 300, "converts": False, "minutes": 0}]
    assert card["thumbnail"].startswith("data:image/") and card["url"] == URL


def test_card_adds_up_all_films_of_a_post(w, monkeypatch):
    w.found = Found("Instagram", "Post", "ktos", 20, "", [{**FILM, "id": "1"}, {**FILM, "id": "2"}])
    known = {"1": [Variant(1080, 30, ("a",), True, 100, 1), Variant(720, 30, ("b",), False, 50, 0)], "2": [Variant(720, 30, ("c",), False, 40, 0)]}
    monkeypatch.setattr(links, "variants", lambda platform, film: known[film["id"]])
    card = w.d.look(URL)
    assert card["count"] == 2 and [(q["lines"], q["size"], q["converts"]) for q in card["qualities"]] == [(1080, 140, True), (720, 90, False)]


# --- cała droga ---

def test_file_lands_in_the_folder(w):
    w.d.look(URL)
    w.d.add(URL, "mp4", 1080)
    assert w.job["title"] == "Śmieszny film" and w.job["status"] == "queued"
    w.run()
    assert w.job["status"] == "done" and w.job["message"] == "" and w.names() == ["Śmieszny film.mp4"]
    assert w.job["files"] == [str(w.places.downloads / "Śmieszny film.mp4")] and w.fetched == [("f", "mp4", 1080)]
    assert not list(w.places.tmp.iterdir())


def test_chosen_folder_is_used(w, tmp_path):
    folder = tmp_path / "moje"
    folder.mkdir()
    w.settings.update({"downloads_folder": str(folder)})
    w.d.add(URL, "mp3", 0)
    w.run()
    assert [p.name for p in folder.iterdir()] == ["Śmieszny film.mp3"] and w.names() == []


def test_screen_sees_the_stage_and_progress(w):
    seen = []
    w.during = lambda: seen.append((w.job["status"], w.job["progress"]))
    real = w.store.update_download
    w.store.update_download = lambda job, **fields: (real(job, **fields), seen.append(w.job["status"]) if "status" in fields else None)
    w.d.add(URL, "mp4", 2160)
    w.run()
    assert ("downloading", 0.5) in seen and "converting" in seen


@pytest.mark.parametrize("url, kind, lines", [("https://vimeo.com/1", "mp4", 1080), (URL, "exe", 1080), (URL, "../../x", 1080)])
def test_wrong_order_is_refused(w, url, kind, lines):
    with pytest.raises(links.BadLink):
        w.d.add(url, kind, lines)
    assert w.store.downloads() == []


def test_post_with_three_films_continues_after_restart(w):
    w.found = Found("Instagram", "Post", "ktos", 20, "", [{**FILM, "id": n} for n in "123"])
    w.d.add(URL, "mp4", 1080)
    w.errors = [None, youtube.DownloadFailed("Pobieranie się zerwało.")]
    w.run()
    assert w.names() == ["Post 1.mp4"] and w.job["status"] == "waiting"
    again = Downloader(w.places, w.settings, w.store, online=lambda: True, clock=lambda: w.now + 3600)
    again.recover()
    while again.tick():
        pass
    assert w.names() == ["Post 1.mp4", "Post 2.mp4", "Post 3.mp4"] and [f[0] for f in w.fetched] == ["1", "2", "2", "3"]


def test_interrupted_work_returns_to_the_queue(w):
    w.d.add(URL, "mp4", 1080)
    w.store.update_download(w.job["id"], status="converting", progress=0.4)
    w.d.recover()
    assert (w.job["status"], w.job["progress"]) == ("queued", 0)


# --- usuwanie i przerywanie ---

def test_removing_during_work_stops_it_and_cleans_up(w):
    w.d.add(URL, "mp4", 1080)
    w.during = lambda: w.d.remove(w.job["id"])
    w.run()
    assert w.store.downloads() == [] and w.names() == [] and not list(w.places.tmp.iterdir()) and w.store.journal() == []


def test_finished_file_stays_after_removing_from_the_list(w):
    w.d.add(URL, "mp4", 1080)
    w.run()
    w.d.remove(w.job["id"])
    assert w.store.downloads() == [] and w.names() == ["Śmieszny film.mp4"]


def test_stopping_the_program_keeps_what_was_started(w):
    w.d.add(URL, "mp4", 1080)
    w.during = w.d.stop
    w.d.tick()
    w.d.recover()
    assert w.job["status"] == "queued" and w.store.journal() == []
    assert (w.places.tmp / f"pobieranie-{w.job['id']}" / "zrodlo.mkv.part").exists()


# --- gdy coś pójdzie nie tak ---

def test_missing_folder_waits_and_does_not_download_again(w, tmp_path):
    folder = tmp_path / "udzial"
    w.settings.update({"downloads_folder": str(folder)})
    w.d.add(URL, "mp4", 1080)
    w.run()
    assert w.job["status"] == "waiting" and "Folder" in w.job["message"] and w.store.journal() == []
    folder.mkdir()
    w.now += 61
    w.run()
    assert w.job["status"] == "done" and [p.name for p in folder.iterdir()] == ["Śmieszny film.mp4"] and len(w.fetched) == 1


def test_no_internet_waits_without_counting_attempts(w):
    w.online, w.errors = False, [youtube.DownloadFailed("Pobieranie się zerwało.")] * 5
    w.d.add(URL, "mp4", 1080)
    for _ in range(5):
        w.run()
        assert w.job["status"] == "waiting" and "internetu" in w.job["message"]
        w.now += 61
    w.online = True
    w.run()
    assert w.job["status"] == "done"


def test_three_failures_end_with_an_explanation(w):
    w.errors = [youtube.DownloadFailed("Pobieranie się zerwało.")] * 3
    w.d.add(URL, "mp4", 1080)
    for _ in range(4):
        w.run()
        w.now += 3600
    assert w.job["status"] == "error" and w.job["message"] == "Pobieranie się zerwało." and len(w.fetched) == 3 and len(w.store.journal()) == 1
    w.d.retry(w.job["id"])
    w.run()
    assert w.job["status"] == "done"


@pytest.mark.parametrize("error", [youtube.VideoUnavailable("Film jest prywatny."), youtube.NotEnoughSpace("Potrzeba ok. 9 GB, wolne jest 1 GB.")])
def test_what_waiting_cannot_fix_is_said_at_once(w, error):
    w.errors = [error]
    w.d.add(URL, "mp4", 1080)
    w.run()
    assert w.job["status"] == "error" and w.job["message"] == str(error) and len(w.fetched) == 1


def test_unexpected_error_does_not_stop_the_queue(w):
    w.errors = [RuntimeError("bum /Users/ktos/tajne")]
    w.d.add(URL, "mp4", 1080)
    w.d.add(URL, "mp3", 0)
    w.run()
    first, second = w.store.downloads()
    assert first["status"] == "error" and "dzienniku" in first["message"] and "bum" not in first["message"]
    assert second["status"] == "done" and "bum" in w.store.journal()[0]["details"]


def test_disconnected_disk_stops_the_queue(w, monkeypatch):
    w.d.add(URL, "mp4", 1080)
    monkeypatch.setattr(type(w.places), "work_disk_ready", lambda self: False)
    assert w.d.tick() is False and w.job["status"] == "queued" and w.fetched == []


def test_damaged_conversion_is_tried_again(w):
    w.errors = [media.MediaError("moov atom not found")]
    w.d.add(URL, "mp4", 1080)
    w.run()
    assert w.job["status"] == "waiting" and "moov" not in w.job["message"]


def test_works_in_the_background(w):
    w.d.start()
    w.d.add(URL, "mp4", 1080)
    deadline = time.time() + 5
    while w.job["status"] != "done" and time.time() < deadline:
        time.sleep(0.01)
    w.d.stop()
    assert w.job["status"] == "done" and not w.d._thread.is_alive()
