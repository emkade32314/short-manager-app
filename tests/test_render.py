import array
import subprocess

import pytest

from shortmanager import captions, cut, media, render
from shortmanager.cut import Cut
from shortmanager.layout import layout_for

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
    return cut.plan({"kind": "natural", "start_s": start, "end_s": end, "hook": None})


def with_hook(start, end):
    return cut.plan({"kind": "cold_open", "start_s": 2.0, "end_s": 4.0, "hook": {"start_s": start, "end_s": end}})


@pytest.fixture(scope="module")
def reel(film, title, tmp_path_factory):
    out = tmp_path_factory.mktemp("rolka") / "rolka.mp4"
    seen = []
    render.compose(film, with_hook(12.0, 13.5), title, out, seen.append)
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


@pytest.mark.parametrize("shade, darkest, brightest", [("white", 80, 125), ("0x606060", 45, 65)], ids=["jasne niebo", "ciemna scena"])
def test_title_is_readable_on_any_background(title, tmp_path, shade, darkest, brightest):
    """Żółty tytuł na białym niebie ginął. Jasne miejsca tła są ściemniane mocniej, ciemne zostają."""
    media.run_ffmpeg(["-f", "lavfi", "-i", f"color={shade}:s=640x360:r=25:d=2", "-c:v", "libx264", "-preset", "ultrafast", str(tmp_path / "film.mp4")])
    render.compose(tmp_path / "film.mp4", natural(0.0, 1.0), title, tmp_path / "rolka.mp4")
    assert all(darkest <= value <= brightest for value in pixel(tmp_path / "rolka.mp4", 0.5, 100, 300))


def test_sound_does_not_drift(reel):
    raw = subprocess.run([media.FFMPEG, "-v", "error", "-i", str(reel), "-map", "0:a", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True)
    samples = array.array("h", raw.stdout)
    assert abs(len(samples) / 8000 - 3.5) <= 0.1
    assert max(samples[8000:9000]) > 500 and max(samples[16000:17000]) > 500


def sound_of(reel):
    raw = subprocess.run([media.FFMPEG, "-v", "error", "-i", str(reel), "-map", "0:a", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True)
    return array.array("h", raw.stdout)


@pytest.fixture(scope="module")
def edited(film, title, tmp_path_factory):
    """Dwa kawałki, wyciszenie od 0,4 do 0,7 s i napis od 1,2 do 2 s."""
    out = tmp_path_factory.mktemp("ze zmianami, \'2\'") / "rolka.mp4"
    what = Cut(((2.0, 1.0), (12.0, 1.5)), mutes=((0.4, 0.7),), captions=((1.2, 2.0, "Zażółć {gęślą}, 100%"),))
    render.compose(film, what, title, out)
    render.check(out, film, what)
    return out


def test_muted_place_is_silent_and_the_rest_is_not(edited):
    samples = sound_of(edited)
    assert abs(len(samples) / 8000 - 2.5) <= 0.1
    loud = [max(map(abs, samples[round(a * 8000):round(b * 8000)])) for a, b in ((0.1, 0.38), (0.42, 0.68), (0.72, 0.95), (1.1, 2.4))]
    assert loud[1] < 30 and min(loud[0], loud[2], loud[3]) > 500


def caption_area(reel, second):
    top = layout_for(640, 360).captions_top
    done = subprocess.run([media.FFMPEG, "-v", "error", "-ss", str(second), "-i", str(reel), "-frames:v", "1", "-vf", f"crop=1800:220:180:{top}",
                           "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True)
    return sum(value > 225 for value in done.stdout) / len(done.stdout)


def test_caption_shows_only_in_its_time(edited):
    assert caption_area(edited, 1.5) > 0.05
    assert caption_area(edited, 0.8) == caption_area(edited, 2.2) == 0


def test_captions_stay_above_the_buttons_of_tiktok():
    assert layout_for(1920, 1080).captions_top == layout_for(1080, 1920).captions_top == layout_for(1080, 1080).captions_top == 2880


def test_caption_file(tmp_path):
    captions.write([(1.2, 62.345, "raz {dwa} \\N trzy\nN")], 2881, tmp_path / "n.ass")
    lines = (tmp_path / "n.ass").read_text(encoding="utf-8").splitlines()
    assert lines[-1] == "Dialogue: 0,0:00:01.20,0:01:02.35,Napis,,0,0,0,,raz \\{dwa\\} /N trzy N"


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
    render.check(reel, film, with_hook(12.0, 13.5))


def test_reel_that_opens_with_something_else_fails(film, reel):
    with pytest.raises(render.BadReel, match="początek"):
        render.check(reel, film, with_hook(5.0, 6.5))


def test_reel_of_wrong_length_fails(film, reel):
    with pytest.raises(render.BadReel, match="długość"):
        render.check(reel, film, natural(2, 9))
