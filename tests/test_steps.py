"""Prawdziwy ffmpeg od wybranego początku do gotowego pliku. After Effects i Gemini są podstawione."""
import pytest

from shortmanager import faces, gemini, media, template
from shortmanager.settings import Settings
from shortmanager.steps import Steps

OPENING = {"kind": "cold_open", "start_s": 1.0, "end_s": 11.0, "hook": {"start_s": 14.0, "end_s": 16.0}}


@pytest.fixture
def world(places, tmp_path, monkeypatch):
    """Film 20 s z ciszą od 5 do 7 s."""
    film = tmp_path / "film.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=20", "-f", "lavfi", "-i", "sine=440:d=20", "-af", "volume=0:enable='between(t,5,7)'",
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
    return w


def test_words_of_all_reels_come_from_one_request(world):
    world.heard = [[0.5, 1.0, "raz"], [4.0, 4.4, "dwa"], [14.5, 15.0, "trzy"]]  # 0-2 wstawka, 3-13 moment, 14-24 druga rolka
    second = {"opening": {"kind": "natural", "start_s": 5.0, "end_s": 15.0, "hook": None}}
    found = world.steps.words(world.film_row, [{"opening": OPENING}, second])
    assert found == [[[[14.5, 15.0, "raz"]], [[2.0, 2.4, "dwa"]]], [[[5.5, 6.0, "trzy"]]]]
    assert world.asked == [25.0] and world.models == gemini.TRANSCRIBE_MODELS


def test_everything_off_keeps_the_whole_reel(world):
    assert world.make(None) == 12 and world.make([[], []]) == 12


def test_silence_is_cut_only_when_asked_and_heard(world):
    world.settings.update({"cut_silence": True})
    assert world.make([[], []]) == pytest.approx(12 - 1.7, abs=0.08)
    assert world.make(None) == 12  # przełączone w trakcie: słów jeszcze nie ma, więc niczego nie ucinamy


def test_captions_and_mutes_do_not_change_the_length(world):
    world.settings.update({"captions": True, "mute_curses": True})
    assert world.make([[[14.5, 15, "kurwa"]], [[2, 2.5, "Zimno!"]]]) == 12
    levels = media.levels(world.out, 0, 2)
    assert max(levels[21:39]) * 100 < min(levels[2:18])
