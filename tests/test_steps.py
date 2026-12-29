"""Prawdziwy ffmpeg od wybranego początku do gotowego pliku. After Effects i Gemini są podstawione."""
import pytest

from shortmanager import faces, gemini, media, template
from shortmanager.settings import Settings
from shortmanager.steps import Steps

OPENING = {"kind": "cold_open", "start_s": 1.0, "end_s": 6.0, "hook": {"start_s": 8.0, "end_s": 9.0}}


@pytest.fixture
def world(places, tmp_path, monkeypatch):
    """Film 10 s z ciszą od 3,5 do 5 s."""
    film = tmp_path / "film.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "color=red:s=320x180:r=25:d=10", "-f", "lavfi", "-i", "sine=440:d=10", "-af", "volume=0:enable='between(t,3.5,5)'",
                      "-c:v", "libx264", "-preset", "ultrafast", str(film)])
    picture = tmp_path / "klatka.tif"
    media.run_ffmpeg(["-f", "lavfi", "-i", "color=black@0:s=2160x3840,format=rgba", "-frames:v", "1", str(picture)])

    class World:
        settings, asked, heard = Settings(places.settings_file), [], []
        film_row = {"id": "aaaaaaaaaaa", "file": str(film)}

        def transcribe(self, audio, mime, seconds):
            self.asked.append(seconds)
            return self.heard

        def client(self, models):
            self.models = models
            return self
    w = World()
    monkeypatch.setattr(template, "Template", lambda path: None)
    monkeypatch.setattr(template, "render", lambda *args: picture)
    monkeypatch.setattr(faces, "opens_with_face", lambda *args: True)
    w.steps = Steps(places, w.settings, w.client)
    w.out = tmp_path / "rolka.mp4"

    def make(speech):
        length = w.steps.render(w.film_row, {"title": "TYTUŁ", "opening": OPENING, "speech": speech}, w.out, lambda done: None)
        assert abs(media.probe(w.out)["duration"] - length) < 0.1
        return length
    w.make = make
    w.length = lambda speech: w.steps._cut(w.film_row, {"opening": OPENING, "speech": speech}, 25).length
    return w


def test_words_of_all_reels_come_from_one_request(world):
    world.heard = [[0.5, 0.9, "raz"], [3.0, 3.4, "dwa"], [8.5, 9.0, "trzy"]]  # 0-1 wstawka, 2-7 moment, 8-11 druga rolka
    second = {"opening": {"kind": "natural", "start_s": 5.0, "end_s": 8.0, "hook": None}}
    found = world.steps.words(world.film_row, [{"opening": OPENING}, second])
    assert found == [[[[8.5, 8.9, "raz"]], [[2.0, 2.4, "dwa"]]], [[[5.5, 6.0, "trzy"]]]]
    assert world.asked == [12.0] and world.models == gemini.TRANSCRIBE_MODELS


def test_everything_off_keeps_the_whole_reel(world):
    assert world.make([[], []]) == 6 and world.length(None) == 6


def test_silence_is_cut_only_when_asked_and_heard(world):
    world.settings.update({"cut_silence": True})
    assert world.make([[], []]) == pytest.approx(6 - 1.2, abs=0.08)
    assert world.length(None) == 6  # przełączone w trakcie: słów jeszcze nie ma, więc niczego nie ucinamy


def test_captions_and_mutes_do_not_change_the_length(world):
    world.settings.update({"captions": True, "mute_curses": True})
    assert world.make([[[8.4, 8.8, "kurwa"]], [[2, 2.5, "Zimno!"]]]) == 6
    levels = media.levels(world.out, 0, 1)
    assert max(levels[17:31]) * 100 < min(levels[2:14])
