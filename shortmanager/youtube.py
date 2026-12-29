"""YouTube: rozpoznanie linku i pobranie filmu z oryginalną ścieżką dźwiękową."""
import re
import shutil
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yt_dlp

from . import media, places

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
NOT_ORIGINAL = re.compile(r"dubb|descriptive|lektor|audiodeskrypc", re.I)
LOGIN = "Ten post wymaga zalogowania albo już go nie ma. Program pobiera tylko to, co widać bez konta."
PERMANENT = [
    ("private video", "Film jest prywatny."),
    ("members-only", "Film jest tylko dla wspierających kanał."),
    ("removed", "Film został usunięty."),
    ("no longer available", "Film nie jest już dostępny."),
    ("video unavailable", "Film jest niedostępny."),
    ("not available in your country", "Film jest zablokowany w Polsce."),
    ("confirm your age", "Film ma ograniczenie wiekowe i wymaga zalogowania."),
    ("without being logged-in", LOGIN),
    ("login required", LOGIN),
    ("registered users", LOGIN),
    ("log in for access", LOGIN),
    ("blocked from accessing", "TikTok nie pokazuje tego filmu. Jest usunięty, prywatny albo niedostępny w Polsce."),
    ("unsupported url", "Pod tym linkiem nie ma filmu."),
    ("no suitable extractor", "Pod tym linkiem nie ma filmu."),
    ("no video in this post", "W tym poście nie ma filmu."),
]


class VideoUnavailable(Exception):
    """Tego filmu nie da się pobrać i ponawianie nic nie zmieni."""


class NoOriginalAudio(VideoUnavailable):
    """Nie wiadomo, która ścieżka dźwiękowa jest oryginalna."""


class DownloadFailed(Exception):
    """Pobieranie się zerwało. Warto spróbować ponownie."""


class NotEnoughSpace(Exception):
    """Na dysku z filmami jest za mało miejsca."""


def video_id(url):
    """Identyfikator filmu z dowolnej postaci linku albo None."""
    url = (url or "").strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return None
    path = parsed.path.strip("/").split("/")
    if parsed.hostname == "youtu.be":
        found = path[0]
    elif parsed.hostname in HOSTS and path[0] in ("shorts", "live", "embed") and len(path) > 1:
        found = path[1]
    elif parsed.hostname in HOSTS and path[0] == "watch":
        found = parse_qs(parsed.query).get("v", [""])[0]
    else:
        return None
    return found if re.fullmatch(r"[\w-]{11}", found) else None


def original_audio(formats):
    """Najlepsza oryginalna ścieżka. Dubbingu i lektora nie bierze nigdy."""
    tracks = [f for f in formats if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")]
    clean = [f for f in tracks if not NOT_ORIGINAL.search(f.get("format_note") or "")]
    marked = [f for f in clean if f.get("language_preference") == 10 or re.search(r"original|oryginal", f.get("format_note") or "", re.I)]
    chosen = marked or clean
    if not chosen:
        raise NoOriginalAudio("Film ma tylko dubbing albo lektora, bez oryginalnego dźwięku.")
    if len({f.get("language") for f in chosen}) > 1:
        raise NoOriginalAudio("Film ma kilka ścieżek językowych i żadna nie jest oznaczona jako oryginalna.")

    def quality(f):
        plain = not str(f["format_id"]).endswith("-drc")  # DRC to ścieżka ze spłaszczoną głośnością
        return plain, (f.get("acodec") or "").startswith("mp4a"), f.get("abr") or f.get("tbr") or 0
    return max(chosen, key=quality)


def pick_streams(formats, max_height=1080):
    """Wybiera obraz (do 1080 linii, chętniej H.264) i oryginalny dźwięk."""
    def lines(f):
        return min(f.get("height") or 0, f.get("width") or 10**6)

    videos = [f for f in formats if f.get("vcodec") not in (None, "none") and f.get("acodec") in (None, "none") and lines(f)]
    if not videos:
        raise VideoUnavailable("YouTube nie podał obrazu dla tego filmu.")
    fitting = [f for f in videos if lines(f) <= max_height] or [min(videos, key=lines)]
    video = max(fitting, key=lambda f: (lines(f), f["vcodec"].startswith("avc1"), f.get("tbr") or 0))
    return video, original_audio(formats)


def stream_size(stream, duration):
    """Rozmiar strumienia w bajtach. Bez danych od YouTube liczony z przepływności (kb/s)."""
    known = stream.get("filesize") or stream.get("filesize_approx")
    return int(known or (stream.get("tbr") or stream.get("abr") or 0) * 1000 / 8 * (duration or 0))


def _node():
    """Node jest potrzebny do YouTube. Aplikacja uruchomiona z ikony nie widzi tego z systemu, więc ma własny."""
    own = places.TOOLS / "node"
    return {"path": str(own)} if own.exists() else {}


def options(**extra):
    """Wspólne ustawienia yt-dlp: bez list odtwarzania i bez napisów."""
    return {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "retries": 5, "fragment_retries": 10,
            "js_runtimes": {"node": _node()}, "ffmpeg_location": media.FFMPEG, "writesubtitles": False,
            "writeautomaticsub": False, **extra}


def call(work):
    """Zamienia błędy yt-dlp na zwykłe zdania i rozdziela trwałe od chwilowych."""
    try:
        return work()
    except yt_dlp.utils.DownloadError as error:
        if isinstance((error.exc_info or (None, None))[1], media.Cancelled):
            raise error.exc_info[1] from None
        text = re.sub(r"\x1b\[[\d;]*m", "", str(error))
        for sign, meaning in PERMANENT:
            if sign in text.lower():
                raise VideoUnavailable(meaning) from error
        raise DownloadFailed("Pobieranie się zerwało.") from error


def forget_sound(folder, stem, format_id):
    """Zaczęty dźwięk pobiera się od nowa. YouTube numeruje ścieżki za każdym razem inaczej, więc dalszy ciąg mógłby być w innym języku."""
    for file in Path(folder).glob(f"{stem}.f{format_id}.*"):
        file.unlink()


def inspect(url):
    """Dane filmu i wybrane strumienie, bez pobierania."""
    with yt_dlp.YoutubeDL(options()) as ydl:
        info = call(lambda: ydl.extract_info(url, download=False))
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise VideoUnavailable("To transmisja na żywo. Dodaj film, gdy się skończy.")
    video, audio = pick_streams(info.get("formats") or [])
    return info, video, audio


def download(url, dest_dir, progress=lambda done: None, tell=lambda **facts: None):
    """Pobiera film do `dest_dir/<id>.mp4`. Zerwane pobieranie rusza od miejsca, w którym stanęło."""
    dest_dir = Path(dest_dir)
    info, video, audio = inspect(url)
    tell(title=info.get("title") or info["id"], duration=info.get("duration"))
    size = stream_size(video, info.get("duration")) + stream_size(audio, info.get("duration"))
    free = shutil.disk_usage(dest_dir).free
    needed = size * 2.2 + 2e9
    if free < needed:  # strumienie i złączony plik leżą przez chwilę obok siebie
        raise NotEnoughSpace(f"Potrzeba ok. {needed / 1e9:.0f} GB, wolne jest {free / 1e9:.0f} GB.")

    done = {}

    def hook(event):
        if event["status"] in ("downloading", "finished"):
            done[event["filename"]] = event.get("downloaded_bytes") or 0
            progress(min(1.0, sum(done.values()) / (size or 1)))

    target = dest_dir / f"{info['id']}.mp4"
    forget_sound(dest_dir, info["id"], audio["format_id"])
    chosen = options(format=f"{video['format_id']}+{audio['format_id']}", merge_output_format="mp4",
                     outtmpl=str(dest_dir / "%(id)s.%(ext)s"), progress_hooks=[hook], http_chunk_size=10 << 20)
    with yt_dlp.YoutubeDL(chosen) as ydl:
        # Te same dane co przy wyborze: przy drugim pytaniu YouTube mógłby inaczej ponumerować ścieżki dźwiękowe.
        call(lambda: ydl.process_ie_result(ydl.sanitize_info(info, remove_private_keys=True), download=True))
    facts = media.probe(target)
    if not facts["has_audio"] or abs(facts["duration"] - (info.get("duration") or facts["duration"])) > 5:
        target.unlink()
        raise DownloadFailed("Pobrany plik jest niepełny.")
    return {"file": str(target), "title": info.get("title") or info["id"], "duration": facts["duration"],
            "audio_note": audio.get("format_note") or audio.get("language") or ""}
