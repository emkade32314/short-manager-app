import pytest

from shortmanager import links, sources, youtube


def picture(fid, width, height, codec="avc1.640028", tbr=1000, sound="none", **more):
    return {"format_id": fid, "vcodec": codec, "acodec": sound, "width": width, "height": height, "tbr": tbr, "fps": 25, **more}


def track(fid, abr=128, codec="mp4a.40.2", note="", lang=None):
    return {"format_id": fid, "vcodec": "none", "acodec": codec, "abr": abr, "format_note": note, "language": lang}


# Tak YouTube opisał film Pateca 29 grudnia 2026: strumień 18 to obraz razem z angielskim dubbingiem.
PATEC = [
    track("140-7", note="English (default), medium", lang="en"), track("140-9", note="Polish original (default), medium", lang="pl"),
    picture("18", 640, 360, "avc1.42001E", 639, "mp4a.40.2", language="en"), picture("134", 640, 360, "avc1.4D401E", 326),
    picture("394", 256, 144, "av01.0.00M.08", 60), picture("137", 1920, 1080, tbr=2709), picture("248", 1920, 1080, "vp9", 1559),
    picture("312", 1920, 1080, tbr=7206, protocol="m3u8_native"),
    picture("313", 3840, 2160, "vp9", 16751), picture("401", 3840, 2160, "av01.0.12M.08", 10940),
    picture("701", 3840, 2160, "av01.0.13M.10.0.110.09", 24632, dynamic_range="HDR10"),
]


def film(formats, duration=600):
    return {"id": "x", "duration": duration, "formats": formats}


# --- rozpoznanie linku ---

@pytest.mark.parametrize("text, platform, url", [
    ("https://youtu.be/87Uk8Z4t55w?si=abc", "YouTube", "https://www.youtube.com/watch?v=87Uk8Z4t55w"),
    ("youtube.com/watch?v=87Uk8Z4t55w&list=PL123", "YouTube", "https://www.youtube.com/watch?v=87Uk8Z4t55w"),
    ("https://www.tiktok.com/@ktos/video/6742501081818877190?lang=pl", "TikTok", "https://www.tiktok.com/@ktos/video/6742501081818877190?lang=pl"),
    ("vm.tiktok.com/ZTR45GpSF/", "TikTok", "https://vm.tiktok.com/ZTR45GpSF/"),
    ("Zobacz to! https://www.instagram.com/reel/CDUMkliABpa/?igsh=1 super", "Instagram", "https://www.instagram.com/reel/CDUMkliABpa/?igsh=1"),
    ("https://m.facebook.com/reel/1195289147628387", "Facebook", "https://m.facebook.com/reel/1195289147628387"),
    ("https://fb.watch/abc123/", "Facebook", "https://fb.watch/abc123/"),
])
def test_platform_from_any_form_of_link(text, platform, url):
    assert links.recognise(text) == (platform, url)


@pytest.mark.parametrize("text", ["", "cokolwiek", "https://vimeo.com/1", "https://youtube.com.evil.com/watch?v=87Uk8Z4t55w", "https://eviltiktok.com/@a/video/1",
                                  "file:///etc/passwd", "https://ktos:haslo@www.tiktok.com/@a/video/1", "https://www.tiktok.com:8080/@a/video/1"])
def test_other_places_are_refused(text):
    with pytest.raises(links.BadLink, match="YouTube, TikToka"):
        links.recognise(text)


@pytest.mark.parametrize("text", ["https://www.youtube.com/playlist?list=PL123", "https://www.youtube.com/@Patecki"])
def test_whole_playlist_or_channel_is_refused_without_reading_it(text):
    with pytest.raises(links.BadLink, match="jednego filmu"):
        links.recognise(text)


def test_shared_link_is_followed_only_within_the_platforms(monkeypatch):
    monkeypatch.setattr(sources, "check_public", lambda url: None)
    hops = {"https://fb.watch/a/": "https://www.facebook.com/watch/?v=1", "https://vm.tiktok.com/b/": "https://evil.com/x",
            "https://www.facebook.com/share/r/c/": "https://www.facebook.com/login/?next=https%3A%2F%2Fwww.facebook.com%2Freel%2F5"}
    assert links.expand("https://fb.watch/a/", hops.get) == "https://www.facebook.com/watch/?v=1"
    assert links.expand("https://www.facebook.com/share/r/c/", hops.get) == "https://www.facebook.com/reel/5"
    assert links.expand("https://www.facebook.com/reel/5", lambda url: pytest.fail("ten link jest już pełny")) == "https://www.facebook.com/reel/5"
    with pytest.raises(links.BadLink):
        links.expand("https://vm.tiktok.com/b/", hops.get)


# --- lista jakości ---

def test_youtube_never_gives_dubbing():
    found = links.variants("YouTube", film(PATEC))
    assert all(v.formats[1] == "140-9" for v in found) and not any("18" in v.formats for v in found)
    assert links.sound("YouTube", film(PATEC)).formats == ("140-9",)


def test_youtube_with_dubbing_only_is_refused():
    formats = [picture("137", 1920, 1080), track("1", note="English - dubbed-auto", lang="en")]
    with pytest.raises(youtube.NoOriginalAudio):
        links.variants("YouTube", film(formats))


def test_list_shows_real_qualities_from_the_best():
    found = links.variants("YouTube", film(PATEC))
    assert [(v.lines, v.formats[0], v.converts) for v in found] == [(2160, "313", True), (1080, "137", False), (360, "134", False)]
    assert found[0].minutes >= 1 and found[1].minutes == 0
    assert found[1].size == pytest.approx((2709 + 128) * 1000 / 8 * 600)


def test_only_av1_in_4k_is_converted_too():
    found = links.variants("YouTube", film([track("140"), picture("401", 3840, 2160, "av01.0.12M.08"), picture("137", 1920, 1080)]))
    assert (found[0].lines, found[0].converts) == (2160, True)


def test_8k_is_left_out_because_plain_mp4_cannot_hold_it():
    found = links.variants("YouTube", film([track("140"), picture("571", 7680, 4320, "av01"), picture("401", 3840, 2160, "av01")]))
    assert [v.lines for v in found] == [2160]


def test_wide_and_vertical_films_have_their_usual_names():
    def lines(width, height):
        return links.variants("TikTok", film([picture("a", width, height, sound="aac")]))[0].lines
    assert [lines(3840, 1600), lines(1080, 1920), lines(576, 1024), lines(854, 480), lines(1080, 1080)] == [2160, 1080, 576, 480, 1080]


def test_tiktok_without_watermark():
    formats = [track("audio", codec="aac"), picture("download", 1080, 1920, "h264", 5000, "aac", format_note="watermarked"),
               picture("h264-0", 576, 1024, "h264", 293, "aac"), picture("h264-1", 576, 1024, "h264", 800, "aac"), picture("byte", 576, 1024, "h265", 900, "aac")]
    assert [(v.formats, v.converts) for v in links.variants("TikTok", film(formats))] == [(("h264-1",), False)]


def test_silent_picture_is_not_offered_when_another_has_sound():
    formats = [picture("dash", 480, 848, "av01", 500), picture("hd", 720, 1280, "h264", None, "aac")]
    assert [v.formats for v in links.variants("Facebook", film(formats))] == [("hd",)]


def test_quality_wins_over_a_guessed_frame_rate():
    """Facebook podaje klatki tylko przy części plików. Brak liczby nie znaczy, że film jest gorszy."""
    formats = [picture("hd", 720, 1280, "h264", 500, "aac", fps=30), track("glos"), picture("dash", 720, 1280, tbr=1800, fps=None)]
    assert links.variants("Instagram", film(formats))[0].formats == ("dash", "glos")
    formats = [track("140"), picture("298", 1280, 720, tbr=900, fps=60), picture("136", 1280, 720, tbr=1200, fps=30)]
    assert links.variants("YouTube", film(formats))[0].formats[0] == "298"


def test_separate_sound_is_added_to_a_silent_picture():
    formats = [track("glos"), picture("dash", 720, 1280)]
    assert links.variants("Instagram", film(formats))[0].formats == ("dash", "glos")


def test_really_silent_film_can_still_be_downloaded():
    formats = [picture("dash", 640, 640)]
    assert links.variants("Instagram", film(formats))[0].formats == ("dash",) and links.sound("Instagram", film(formats)) is None


def test_sound_comes_from_a_whole_film_when_there_is_no_separate_track():
    formats = [picture("sd", 360, 640, "h264", 300, "aac"), picture("hd", 720, 1280, "h264", 900, "aac")]
    assert links.sound("Facebook", film(formats)).formats == ("hd",)


def test_tiktok_sound_is_the_sound_of_the_film_and_not_its_music():
    """Osobna ścieżka na TikToku to podłożona piosenka, często innej długości niż film."""
    formats = [track("audio", codec="aac"), picture("h264-0", 576, 1024, "h264", 293, "aac"), picture("h264-1", 576, 1024, "h264", 800, "aac")]
    assert links.sound("TikTok", film(formats)).formats == ("h264-1",)
    assert links.sound("TikTok", film(formats[:1])).formats == ("audio",)  # pokaz zdjęć ma tylko muzykę


def test_chosen_quality_that_disappeared_becomes_the_nearest_lower():
    found = links.variants("YouTube", film(PATEC))
    assert [links.pick(found, lines).lines for lines in (2160, 1440, 1080, 100)] == [2160, 1080, 1080, 360]


# --- czytanie danych ---

def world(monkeypatch, info, probe=None):
    asked = []

    class FakeYoutube:
        def __init__(self, options):
            asked.append(options)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extract_info(self, url, download):
            if isinstance(info, Exception):
                raise info
            return info

        def sanitize_info(self, info, remove_private_keys=False):
            return {k: v for k, v in info.items() if k != "entries" and not k.startswith("_")}  # tak robi prawdziwa biblioteka

    monkeypatch.setattr(links.yt_dlp, "YoutubeDL", FakeYoutube)
    monkeypatch.setattr(links, "expand", lambda url: url)
    monkeypatch.setattr(links.media, "probe", probe or (lambda *a, **k: pytest.fail("nie ma czego sprawdzać")))
    return asked


def test_unknown_size_is_read_from_the_file_itself(monkeypatch):
    def probe(url, before=()):
        if "zepsuty" in url:
            raise links.media.MediaError("nic")
        return {"width": 720, "height": 1280, "video_codec": "h264", "has_audio": True, "fps": 30.0, "duration": 12.5, "bitrate": 800}
    world(monkeypatch, {"id": "1", "title": "Post", "uploader": "Ktoś", "duration": None, "thumbnail": "https://x/y.jpg", "formats": [
        {"format_id": "sd", "url": "https://x/zepsuty", "vcodec": None, "acodec": None}, {"format_id": "hd", "url": "https://x/hd", "vcodec": None, "acodec": None}]}, probe)
    found = links.inspect("https://www.facebook.com/reel/1")
    assert (found.platform, found.title, found.author, found.duration) == ("Facebook", "Post", "Ktoś", 12.5)
    assert [(v.lines, v.formats, v.size) for v in links.variants("Facebook", found.films[0])] == [(720, ("hd",), 1_250_000)]


def test_post_with_several_films(monkeypatch):
    one = {"id": "1", "title": "A", "duration": 5, "formats": [picture("a", 640, 640, sound="aac")]}
    asked = world(monkeypatch, {"_type": "playlist", "title": "Post", "uploader": "Ktoś", "entries": [one, {"id": "zdjęcie", "formats": []}, {**one, "id": "2"}]})
    found = links.inspect("https://www.instagram.com/p/BQ0eAlwhDrw/")
    assert (found.title, [f["id"] for f in found.films], found.duration) == ("Post", ["1", "2"], 10)
    assert "generic" not in " ".join(asked[0]["allowed_extractors"])


def test_youtube_thumbnail_is_the_one_that_always_exists(monkeypatch):
    world(monkeypatch, {"id": "87Uk8Z4t55w", "title": "Film", "duration": 5, "thumbnail": "https://i.ytimg.com/vi_lc/x/maxresdefault_en.jpg", "formats": PATEC})
    assert links.inspect("https://youtu.be/87Uk8Z4t55w").thumbnail == "https://i.ytimg.com/vi/87Uk8Z4t55w/mqdefault.jpg"


def test_post_without_a_film_and_live_are_refused(monkeypatch):
    world(monkeypatch, {"_type": "playlist", "title": "Zdjęcia", "entries": []})
    with pytest.raises(youtube.VideoUnavailable, match="nie ma filmu"):
        links.inspect("https://www.instagram.com/p/BQ0eAlwhDrw/")
    world(monkeypatch, {"id": "1", "live_status": "is_live", "formats": PATEC})
    with pytest.raises(youtube.VideoUnavailable, match="na żywo"):
        links.inspect("https://youtu.be/87Uk8Z4t55w")


@pytest.mark.parametrize("text, meaning", [
    ("[Instagram] X: Instagram sent an empty media response. Check if this post is accessible in your browser without being logged-in.", "zalogowania"),
    ("[Instagram] X: Requested content is not available, rate-limit reached or login required.", "zalogowania"),
    ("[facebook] X: This video is only available for registered users.", "zalogowania"),
    ("[TikTok] X: Your IP address is blocked from accessing this post", "TikTok nie pokazuje"),
    ("Unsupported URL: https://www.tiktok.com/?_r=1", "nie ma filmu"),
    ("No suitable extractor found for URL https://www.tiktok.com/?_r=1", "nie ma filmu"),
    ("[facebook] 1: No video found. Check if this post is accessible in your browser without being logged-in.", "zalogowania"),
    ("[Instagram] X: There is no video in this post", "nie ma filmu"),
])
def test_refusals_are_explained_in_plain_words(monkeypatch, text, meaning):
    world(monkeypatch, youtube.yt_dlp.utils.DownloadError(text))
    with pytest.raises(youtube.VideoUnavailable, match=meaning):
        links.inspect("https://www.tiktok.com/@a/video/1")


def test_facebook_title_without_view_counts():
    assert links.clean_title("9.9K views · 339 reactions | When your trying to hit legs | Beast Camp Training") == "When your trying to hit legs | Beast Camp Training"
    assert links.clean_title("Video | Mój dzień") == "Video | Mój dzień"
    assert links.clean_title("  ") == "Film bez tytułu"


def test_thumbnail_is_always_a_small_picture(monkeypatch, tmp_path):
    big = tmp_path / "duze.png"
    youtube.media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=1280x720", "-frames:v", "1", str(big)])
    assert links.thumbnail("https://x/y", lambda url: ("image/png", big.read_bytes(), url)).startswith("data:image/jpeg;base64,/9j/")
    assert links.thumbnail("https://x/y", lambda url: ("text/html", b"<script>alert(1)</script>", url)) == ""
    assert links.thumbnail("", None) == ""

    def broken(url):
        raise OSError("nie ma internetu")
    assert links.thumbnail("https://x/y", broken) == ""
