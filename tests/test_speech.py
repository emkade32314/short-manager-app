import pytest

from shortmanager import media, speech


class Client:
    def __init__(self, words=()):
        self.words, self.calls = list(words), []

    def transcribe(self, audio, mime, seconds):
        self.calls.append((audio, mime, seconds))
        return [list(w) for w in self.words]


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    path = tmp_path_factory.mktemp("film") / "film.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "color=red:s=64x36:r=25:d=30", "-f", "lavfi", "-i", "sine=440:d=30", "-c:v", "libx264",
                      "-preset", "ultrafast", str(path)])
    return path


def test_all_pieces_go_in_one_request_and_words_come_back_to_their_seconds(film, tmp_path):
    # w nagraniu: kawałek 0-3 s, sekunda przerwy, kawałek 4-9 s
    client = Client([(0.5, 0.9, "raz"), (2.8, 3.4, "ucięte"), (3.5, 3.6, "przerwa"), (4.0, 4.4, "dwa"), (8.5, 9.9, "trzy")])
    heard = speech.listen(client, film, [(10.0, 3.0), (2.0, 5.0)], tmp_path)
    assert heard == [[[10.5, 10.9, "raz"], [12.8, 13.0, "ucięte"]], [[2.0, 2.4, "dwa"], [6.5, 7.0, "trzy"]]]
    assert len(client.calls) == 1 and client.calls[0][1:] == ("audio/ogg", 10.0)
    sound = tmp_path / "x.ogg"
    sound.write_bytes(client.calls[0][0])
    assert abs(media.probe(sound, need_video=False)["duration"] - 10) < 0.1


def test_film_without_sound_asks_nobody(film, tmp_path):
    silent = tmp_path / "niemy.mp4"
    media.run_ffmpeg(["-i", str(film), "-an", "-c", "copy", str(silent)])
    client = Client()
    assert speech.listen(client, silent, [(1, 3), (5, 3)], tmp_path) == [[], []] and not client.calls


def test_nothing_to_hear(film, tmp_path):
    assert speech.listen(Client(), film, [], tmp_path) == []
