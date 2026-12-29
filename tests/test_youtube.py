import pytest

from shortmanager import youtube


def video(fid, height, vcodec="avc1.640028", tbr=3000):
    return {"format_id": fid, "vcodec": vcodec, "acodec": "none", "height": height, "tbr": tbr}


def audio(fid, abr, note="", lang=None, pref=None, acodec="mp4a.40.2"):
    return {"format_id": fid, "vcodec": "none", "acodec": acodec, "abr": abr, "format_note": note,
            "language": lang, "language_preference": pref}


VIDEO = [video("137", 1080)]


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=YLupxyhsUVQ",
    "https://www.youtube.com/watch?app=desktop&v=YLupxyhsUVQ&t=5s",
    "https://youtu.be/YLupxyhsUVQ?t=5",
    "youtu.be/YLupxyhsUVQ",
    "https://m.youtube.com/watch?v=YLupxyhsUVQ",
    "https://www.youtube.com/shorts/YLupxyhsUVQ",
    "https://www.youtube.com/live/YLupxyhsUVQ?si=x",
    "  https://music.youtube.com/watch?v=YLupxyhsUVQ  ",
])
def test_video_id_from_every_link_form(url):
    assert youtube.video_id(url) == "YLupxyhsUVQ"


@pytest.mark.parametrize("url", [
    "", "cokolwiek", "https://evil.com/watch?v=YLupxyhsUVQ", "https://youtube.com.evil.com/watch?v=YLupxyhsUVQ",
    "https://www.youtube.com/@kanal", "https://www.youtube.com/watch?v=krotkie", "file:///etc/passwd",
])
def test_not_a_film_link(url):
    assert youtube.video_id(url) is None


def test_original_wins_over_better_dubbing():
    formats = VIDEO + [
        audio("140-en", 256, "English dubbed-auto, medium", "en", -1),
        audio("140-pl", 128, "Polish original (default), medium", "pl", 10),
    ]
    assert youtube.pick_streams(formats)[1]["format_id"] == "140-pl"


def test_original_named_only_in_description():
    formats = VIDEO + [audio("1", 128, "English", "en"), audio("2", 128, "Polish original", "pl")]
    assert youtube.pick_streams(formats)[1]["format_id"] == "2"


def test_single_unlabelled_track_is_fine_and_best_quality_wins():
    formats = VIDEO + [audio("139", 48), audio("140", 128), audio("140-drc", 129, "medium, DRC")]
    assert youtube.pick_streams(formats)[1]["format_id"] == "140"


def test_two_languages_without_original_stop_the_film():
    with pytest.raises(youtube.NoOriginalAudio):
        youtube.pick_streams(VIDEO + [audio("1", 128, "Polish", "pl"), audio("2", 128, "English", "en")])


def test_only_dubbing_stops_the_film():
    with pytest.raises(youtube.NoOriginalAudio):
        youtube.pick_streams(VIDEO + [audio("1", 128, "Polish dubbed-auto", "pl", -1)])


def test_audio_description_is_not_the_original():
    formats = VIDEO + [audio("1", 200, "Polish descriptive", "pl", -10), audio("2", 128, "Polish", "pl")]
    assert youtube.pick_streams(formats)[1]["format_id"] == "2"


def test_video_up_to_1080_prefers_h264_at_same_height():
    formats = [video("401", 2160, "av01"), video("399", 1080, "av01", 5000), video("137", 1080), video("136", 720), audio("140", 128)]
    assert youtube.pick_streams(formats)[0]["format_id"] == "137"


def test_vertical_film_is_measured_by_its_shorter_side():
    tall = {**video("v", 1920), "width": 1080}
    assert youtube.pick_streams([tall, {**video("s", 1280), "width": 720}, audio("140", 128)])[0]["format_id"] == "v"


def test_size_is_estimated_when_youtube_does_not_give_it():
    assert youtube.stream_size({"filesize": 10}, 100) == 10
    assert youtube.stream_size({"tbr": 800}, 100) == 10_000_000
    assert youtube.stream_size({}, 100) == 0


def test_downloads_exactly_the_track_it_chose(tmp_path, monkeypatch):
    """YouTube numeruje ścieżki przy każdym pytaniu od nowa, więc drugie pytanie mogłoby podstawić dubbing."""
    asked, taken = [], {}

    class FakeYoutube:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extract_info(self, url, download):
            asked.append(download)
            languages = ("en", "pl") if len(asked) == 1 else ("pl", "en")
            sound = [{"format_id": f"140-{n}", "vcodec": "none", "acodec": "mp4a", "language": lang, "abr": 128, "filesize": 10,
                      "format_note": "Polish original" if lang == "pl" else "English - dubbed"} for n, lang in enumerate(languages)]
            return {"id": "aaaaaaaaaaa", "title": "Film", "duration": 10,
                    "formats": [{"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080, "width": 1920, "filesize": 10}, *sound]}

        def sanitize_info(self, info, remove_private_keys=False):
            return info

        def process_ie_result(self, info, download):
            audio = self.options["format"].split("+")[1]
            taken.update(next(f for f in info["formats"] if f["format_id"] == audio))
            (tmp_path / "aaaaaaaaaaa.mp4").write_bytes(b"film")

    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", FakeYoutube)
    monkeypatch.setattr(youtube.media, "probe", lambda path: {"has_audio": True, "duration": 10.0})
    # Zaczęty dźwięk z poprzedniego razu mógł być innym językiem pod tym samym numerem. Obraz jest zawsze ten sam.
    for name in ("aaaaaaaaaaa.f140-1.m4a.part", "aaaaaaaaaaa.f140-1.m4a.ytdl", "aaaaaaaaaaa.f137.mp4.part"):
        (tmp_path / name).write_bytes(b"x")
    youtube.download("https://youtu.be/aaaaaaaaaaa", tmp_path)
    assert asked == [False] and taken["language"] == "pl"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["aaaaaaaaaaa.f137.mp4.part", "aaaaaaaaaaa.mp4"]


def test_technical_error_is_kept_out_of_the_message():
    def broken():
        raise youtube.yt_dlp.utils.DownloadError("ERROR: [Errno 54] Connection reset by peer")
    with pytest.raises(youtube.DownloadFailed) as caught:
        youtube.call(broken)
    assert str(caught.value) == "Pobieranie się zerwało." and "Errno 54" in str(caught.value.__cause__)
