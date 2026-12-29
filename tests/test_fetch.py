import shutil

import pytest

from shortmanager import fetch, media, youtube
from shortmanager.links import Variant

SECONDS = 3


def make(path, picture, sound, size="642x362"):
    """Mały film w podanych kodekach. Rozmiar jest celowo taki, że połowa wysokości wypada na liczbę nieparzystą."""
    media.run_ffmpeg(["-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={SECONDS}", *(["-f", "lavfi", "-i", f"sine=440:d={SECONDS}"] if sound else []),
                      "-c:v", *picture, "-pix_fmt", "yuv420p", *(["-c:a", *sound] if sound else []), str(path)])
    return path


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    folder = tmp_path_factory.mktemp("zrodla")
    vp9 = ["libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8"]
    x264 = ["libx264", "-preset", "ultrafast"]
    sound = folder / "piosenka.m4a"
    media.run_ffmpeg(["-f", "lavfi", "-i", f"sine=440:d={SECONDS}", "-c:a", "aac", str(sound)])
    return {"vp9": make(folder / "a.mkv", vp9, ["aac"]), "h264": make(folder / "b.mp4", x264, ["aac"]), "opus": make(folder / "c.mkv", x264, ["libopus"]),
            "niemy": make(folder / "d.mkv", vp9, None), "piosenka": sound}


class World:
    def __init__(self, sources, folder, monkeypatch):
        self.sources, self.folder, self.stages, self.seen, self.taken = sources, folder, [], [], []
        self.monkeypatch, self.source = monkeypatch, None
        monkeypatch.setattr(fetch.links, "variants", lambda platform, film: [Variant(2160, 25, ("313", "140"), True, 1000, 1), Variant(1080, 25, ("137", "140"), False, 500, 0)])
        monkeypatch.setattr(fetch.links, "sound", lambda platform, film: Variant(0, 0, ("140",), False, 100, 0))
        monkeypatch.setattr(fetch, "_download", self.download)

    def download(self, platform, film, variant, folder, progress):
        self.taken.append(variant.formats)
        progress(1.0)
        return shutil.copy(self.sources[self.source], folder / f"zrodlo{self.sources[self.source].suffix}")

    def fetch(self, source, kind="mp4", lines=2160, duration=SECONDS, progress=None):
        self.source = source
        return fetch.fetch("YouTube", {"id": "x", "duration": duration}, kind, lines, self.folder, progress or self.seen.append, self.stages.append)


@pytest.fixture
def w(sources, tmp_path, monkeypatch):
    return World(sources, tmp_path, monkeypatch)


def test_vp9_becomes_plain_h264(w):
    out = w.fetch("vp9")
    facts = media.probe(out)
    assert out.suffix == ".mp4" and (facts["video_codec"], facts["audio_codec"], facts["has_audio"]) == ("h264", "aac", True)
    assert (facts["width"], facts["height"], facts["fps"]) == (642, 362, 30.0) and facts["duration"] == pytest.approx(SECONDS, abs=0.1)
    assert w.stages == ["converting"] and w.taken == [("313", "140")]
    assert [p.name for p in w.folder.iterdir()] == [out.name]  # źródło nie zajmuje już miejsca


def test_picture_survives_the_conversion(w, sources):
    out = w.fetch("vp9")
    first, second = (media.frames(p, [1], w.folder / n, width=64)[1] for p, n in ((sources["vp9"], "a"), (out, "b")))
    raw = [media.subprocess.run([media.FFMPEG, "-v", "error", "-i", str(p), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout for p in (first, second)]
    assert len(raw[0]) > 1000 and sum(abs(a - b) for a, b in zip(*raw)) / len(raw[0]) < 6


def test_h264_is_not_touched(w, sources):
    out = w.fetch("h264", lines=1080)
    assert out.read_bytes() == sources["h264"].read_bytes() and w.stages == [] and w.taken == [("137", "140")]


def test_only_the_sound_changes_when_the_picture_is_already_plain(w):
    facts = media.probe(w.fetch("opus", lines=1080))
    assert (facts["video_codec"], facts["audio_codec"]) == ("h264", "aac")


def test_silent_film_stays_silent(w):
    assert media.probe(w.fetch("niemy"))["has_audio"] is False


@pytest.mark.parametrize("kind, codec", [("mp3", "mp3"), ("m4a", "aac"), ("wav", "pcm_s16le")])
@pytest.mark.parametrize("source", ["piosenka", "vp9"])
def test_sound_only(w, kind, codec, source):
    out = w.fetch(source, kind)
    facts = media.probe(out, need_video=False)
    assert out.suffix == f".{kind}" and facts["audio_codec"] == codec and facts["video_codec"] is None
    assert facts["duration"] == pytest.approx(SECONDS, abs=0.15) and w.taken == [("140",)]


def test_aac_goes_to_m4a_without_losing_quality(w, sources, monkeypatch):
    used = []
    real = media.run_ffmpeg
    monkeypatch.setattr(fetch.media, "run_ffmpeg", lambda args, **k: (used.append(args), real(args, **k)))
    w.fetch("piosenka", "m4a")
    assert used[0][used[0].index("-c:a") + 1] == "copy"


def test_film_without_sound_says_so(w, monkeypatch):
    monkeypatch.setattr(fetch.links, "sound", lambda platform, film: None)
    with pytest.raises(youtube.VideoUnavailable, match="nie ma dźwięku"):
        w.fetch("niemy", "mp3")


def test_empty_result_is_never_given_to_the_user(w, monkeypatch):
    """ffmpeg potrafi skończyć bez błędu i zostawić pusty plik."""
    real = media.run_ffmpeg
    monkeypatch.setattr(fetch.media, "run_ffmpeg", lambda args, **k: real(["-t", "0.5", *args], **k))
    with pytest.raises(fetch.BadFile):
        w.fetch("vp9")


def test_film_cut_in_half_during_download_is_noticed(w):
    with pytest.raises(youtube.DownloadFailed, match="niepełny"):
        w.fetch("h264", duration=60)


def test_too_little_space_stops_before_downloading(w, monkeypatch):
    monkeypatch.setattr(fetch.shutil, "disk_usage", lambda path: type("U", (), {"free": 5e8})())
    with pytest.raises(youtube.NotEnoughSpace):
        w.fetch("vp9")
    assert w.taken == []


def test_conversion_can_be_stopped(w):
    def stop(done):
        if w.stages:
            raise media.Cancelled
    with pytest.raises(media.Cancelled):
        w.fetch("vp9", progress=stop)


def test_real_download_takes_the_chosen_files(tmp_path, monkeypatch):
    asked, seen = {}, []

    class FakeYoutube:
        def __init__(self, options):
            asked.update(options)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def process_ie_result(self, film, download):
            assert download
            for name, done in (("a", 500), ("b", 500)):
                asked["progress_hooks"][0]({"status": "downloading", "filename": name, "downloaded_bytes": done})
            (tmp_path / "zrodlo.f313.webm.part").write_bytes(b"x")
            (tmp_path / "zrodlo.mkv").write_bytes(b"film")
    monkeypatch.setattr(fetch.yt_dlp, "YoutubeDL", FakeYoutube)
    (tmp_path / "zrodlo.f140.m4a.part").write_bytes("inny język".encode())
    out = fetch._download("YouTube", {"id": "x"}, Variant(2160, 25, ("313", "140"), True, 2000, 1), tmp_path, seen.append)
    assert not (tmp_path / "zrodlo.f140.m4a.part").exists()
    assert out == tmp_path / "zrodlo.mkv" and asked["format"] == "313+140" and seen == [0.25, 0.5]
