import array
import subprocess

import pytest

from shortmanager import media, render

RED, BLUE = "red", "blue"


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    """20 s: pierwsze 10 s czerwone z tonem, potem niebieskie z wyższym tonem."""
    path = tmp_path_factory.mktemp("film") / "film.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "color=red:s=640x360:r=25:d=10", "-f", "lavfi", "-i", "color=blue:s=640x360:r=25:d=10",
                      "-f", "lavfi", "-i", "sine=440:d=20", "-filter_complex", "[0][1]concat[v]", "-map", "[v]", "-map", "2:a",
                      "-c:v", "libx264", "-preset", "ultrafast", str(path)])
    return path


@pytest.fixture(scope="module")
def title(tmp_path_factory):
    """Klatka szablonu: przezroczysta, z białym paskiem u góry."""
    path = tmp_path_factory.mktemp("tytul") / "klatka.tif"
    media.run_ffmpeg(["-f", "lavfi", "-i", "color=black@0:s=2160x3840,format=rgba,drawbox=x=400:y=500:w=1000:h=200:c=white@1:t=fill:replace=1",
                      "-frames:v", "1", str(path)])
    return path


def natural(start=2.0, end=5.0):
    return {"kind": "natural", "start_s": start, "end_s": end, "hook": None}


@pytest.fixture(scope="module")
def reel(film, title, tmp_path_factory):
    out = tmp_path_factory.mktemp("rolka") / "rolka.mp4"
    seen = []
    render.compose(film, {"kind": "cold_open", "start_s": 2.0, "end_s": 4.0, "hook": {"start_s": 12.0, "end_s": 13.5}}, title, out, seen.append)
    assert seen and seen == sorted(seen) and seen[-1] <= 1
    return out


def pixel(video, second, x, y):
    done = subprocess.run([media.FFMPEG, "-v", "error", "-ss", str(second), "-i", str(video), "-frames:v", "1", "-vf", f"crop=16:16:{x}:{y},scale=1:1",
                           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True)
    return tuple(done.stdout[:3])


def test_reel_is_vertical_4k_with_sound(reel):
    info = media.probe(reel)
    assert (info["width"], info["height"], info["video_codec"]) == (2160, 3840, "h264")
    assert info["has_audio"] and abs(info["duration"] - 3.5) <= 0.1


def test_hook_comes_first_then_the_moment(reel):
    r, _, b = pixel(reel, 0.5, 1080, 1920)
    assert b > 200 and r < 60
    r, _, b = pixel(reel, 2.5, 1080, 1920)
    assert r > 200 and b < 60


def test_title_covers_the_whole_reel_and_background_is_darker(reel):
    for second in (0.2, 3.2):
        assert min(pixel(reel, second, 900, 600)) > 225
    assert pixel(reel, 2.5, 1080, 300)[0] < pixel(reel, 2.5, 1080, 1920)[0] - 20


def test_sound_does_not_drift(reel):
    raw = subprocess.run([media.FFMPEG, "-v", "error", "-i", str(reel), "-map", "0:a", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True)
    samples = array.array("h", raw.stdout)
    assert abs(len(samples) / 8000 - 3.5) <= 0.1
    assert max(samples[8000:9000]) > 500 and max(samples[16000:17000]) > 500


def test_film_without_sound(film, title, tmp_path):
    silent = tmp_path / "niemy.mp4"
    media.run_ffmpeg(["-i", str(film), "-an", "-c", "copy", str(silent)])
    render.compose(silent, natural(), title, tmp_path / "r.mp4")
    info = media.probe(tmp_path / "r.mp4")
    assert abs(info["duration"] - 3) <= 0.1 and info["has_audio"]


def test_vertical_film(title, tmp_path):
    tall = tmp_path / "pion.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "color=red:s=360x640:r=30:d=6", "-c:v", "libx264", str(tall)])
    render.compose(tall, natural(1, 3), title, tmp_path / "r.mp4")
    assert pixel(tmp_path / "r.mp4", 1, 1080, 200)[0] > 200


def test_stopping_leaves_no_half_file(film, title, tmp_path):
    def stop(done):
        raise media.Cancelled
    with pytest.raises(media.Cancelled):
        render.compose(film, natural(), title, tmp_path / "r.mp4", stop)
    assert not (tmp_path / "r.mp4").exists()


# --- kontrola gotowej rolki ---

def test_good_reel_passes(film, reel):
    render.check(reel, film, {"kind": "cold_open", "start_s": 2.0, "end_s": 4.0, "hook": {"start_s": 12.0, "end_s": 13.5}})


def test_reel_that_opens_with_something_else_fails(film, reel):
    with pytest.raises(render.BadReel, match="początek"):
        render.check(reel, film, {"kind": "cold_open", "start_s": 2.0, "end_s": 4.0, "hook": {"start_s": 5.0, "end_s": 6.5}})


def test_reel_of_wrong_length_fails(film, reel):
    with pytest.raises(render.BadReel, match="długość"):
        render.check(reel, film, natural(2, 9))


# --- zapis do folderu ---

@pytest.fixture
def ready(tmp_path):
    path = tmp_path / "gotowe" / "a1.mp4"
    path.parent.mkdir()
    path.write_bytes(b"rolka")
    return path


def test_file_lands_under_its_title(ready, tmp_path):
    folder = tmp_path / "rolki"
    folder.mkdir()
    assert render.deliver(ready, folder, "ZGUBIŁ KASK?! 1/2") == folder / "ZGUBIŁ KASK ! 1 2.mp4"
    assert [p.name for p in folder.iterdir()] == ["ZGUBIŁ KASK ! 1 2.mp4"]
    assert not ready.exists()


def test_taken_name_is_never_overwritten(ready, tmp_path):
    folder = tmp_path / "rolki"
    folder.mkdir()
    (folder / "TYTUŁ.mp4").write_bytes(b"stara")
    (folder / "TYTUŁ (2).mp4").write_bytes(b"stara 2")
    assert render.deliver(ready, folder, "TYTUŁ").name == "TYTUŁ (3).mp4"
    assert (folder / "TYTUŁ.mp4").read_bytes() == b"stara"


@pytest.mark.parametrize("folder", ["/Volumes/Nie ma takiego dysku/rolki", "", "nie-istnieje"])
def test_unavailable_folder_keeps_the_reel(ready, tmp_path, folder):
    where = tmp_path / folder if folder == "nie-istnieje" else folder
    with pytest.raises(render.FolderUnavailable):
        render.deliver(ready, where, "TYTUŁ")
    assert ready.read_bytes() == b"rolka"


def test_share_that_drops_during_copying_keeps_the_reel(ready, tmp_path, monkeypatch):
    def drops(source, target):
        target.write_bytes(b"ro")
        raise OSError("Socket is not connected")
    monkeypatch.setattr(render, "_copy", drops)
    folder = tmp_path / "rolki"
    folder.mkdir()
    with pytest.raises(render.FolderUnavailable):
        render.deliver(ready, folder, "TYTUŁ")
    assert ready.exists() and not list(folder.iterdir())
