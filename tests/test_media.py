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
    assert info["video_codec"] == "h264"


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
