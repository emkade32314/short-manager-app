import subprocess
import pytest

from shortmanager import media


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("film") / "a.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=4", "-f", "lavfi", "-i", "sine=d=4",
                      "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])
    return path


def test_probe(clip):
    info = media.probe(clip)
    assert (info["width"], info["height"], info["fps"], info["has_audio"]) == (640, 360, 25.0, True)
    assert info["duration"] == pytest.approx(4, abs=0.1)
    assert info["video_codec"] == "h264" and info["bitrate"] == pytest.approx(clip.stat().st_size * 8 / 1000 / 4, rel=0.1)


def test_frames_at_given_seconds(clip, tmp_path):
    out = media.frames(clip, [0, 1.5, 99], tmp_path, width=320)
    assert sorted(out) == [0, 1.5]  # po końcu filmu nie ma klatki i to nie jest błąd
    assert all(p.stat().st_size > 500 for p in out.values())


def test_error_says_what_failed(tmp_path):
    with pytest.raises(media.MediaError):
        media.probe(tmp_path / "brak.mp4")


def test_progress_reaches_the_end(clip, tmp_path):
    seen = []
    media.run_ffmpeg(["-i", str(clip), "-c", "copy", str(tmp_path / "b.mp4")], duration=4, progress=seen.append)
    assert seen and 0.9 <= seen[-1] <= 1


def test_cropped_frame(clip, tmp_path):
    path = media.frames(clip, [1], tmp_path, width=300, crop="iw/2:ih")[1]
    info = media.probe(path)
    assert (info["width"], info["height"]) == (300, 338)


def test_cut_lands_in_silence(tmp_path):
    path = tmp_path / "glos.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=4", "-f", "lavfi",
                      "-i", "aevalsrc='if(between(t,1.4,1.7),0,sin(2000*t))':d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])
    assert 1.4 <= media.quietest(path, 0.8, 2.2) <= 1.7


def test_silent_film_keeps_the_given_second(tmp_path):
    path = tmp_path / "niemy.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])
    assert media.quietest(path, 0.5, 1.5, default=0.7) == 0.7


@pytest.fixture(scope="module")
def film_with_open_groups(tmp_path_factory):
    """Co sekundę jaśniejszy o 8. Kodowany jak starsze filmy z YouTube: grupy klatek sięgają do poprzednich."""
    path = tmp_path_factory.mktemp("stary") / "film.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "nullsrc=s=320x180:r=30:d=30,geq=lum='16+8*floor(T)':cb=128:cr=128", "-c:v", "libx264",
                      "-x264-params", "open-gop=1:keyint=45:min-keyint=20:bframes=3:scenecut=0", str(path)])
    return path


def brightness(picture):
    raw = subprocess.run([media.FFMPEG, "-v", "error", "-i", str(picture), "-vf", "scale=1:1:out_range=tv,format=yuv420p,extractplanes=y",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    return raw[0]


def test_pictures_come_from_the_seconds_they_claim(film_with_open_groups, tmp_path):
    pictures = media.frames(film_with_open_groups, [i + 0.5 for i in range(1, 29, 3)], tmp_path)
    assert len(pictures) == 10
    for second, picture in pictures.items():
        assert abs(brightness(picture) - (16 + 8 * int(second))) <= 5, second


def test_levels_tell_sound_from_silence(tmp_path):
    from shortmanager import media
    sound = tmp_path / "ton.mp4"
    media.run_ffmpeg(["-f", "lavfi", "-i", "sine=440:d=4", "-af", "volume=0:enable='between(t,1,2)'", str(sound)])
    found = media.levels(sound, 0.5, 2)
    assert len(found) == 80 and max(found[24:56]) * 100 < min(found[2:16]) and min(found[64:78]) > 0
