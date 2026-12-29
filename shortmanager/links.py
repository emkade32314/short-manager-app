"""Linki do Downloadera: jaka to platforma, co to za film i w jakich jakościach naprawdę istnieje."""
import base64
import math
import re
import subprocess
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlsplit

import yt_dlp

from . import media, sources, youtube

PLATFORMS = {"YouTube": ("youtube.com", "youtu.be"), "TikTok": ("tiktok.com",), "Instagram": ("instagram.com",), "Facebook": ("facebook.com", "fb.watch")}
EXTRACTORS = ["youtube", "tiktok.*", "vm.tiktok", "instagram.*", "facebook.*"]  # bez „generic”, który otworzyłby każdą stronę
SHORTCUT = re.compile(r"https://(?:(?:vm|vt)\.tiktok\.com/|(?:\w+\.)?tiktok\.com/t/|fb\.watch/|(?:\w+\.)?(?:facebook|instagram)\.com/share/)")
PLAIN = ("avc", "h264")   # obraz, który trafia do zwykłego MP4 bez zamiany
LARGEST = 4096            # dłuższy bok, jaki mieści H.264
SMALLEST = 360            # niższe jakości widać tylko wtedy, gdy nie ma lepszych
SPEED = 350e6             # zmierzone na M4: tyle pikseli na sekundę zamienia na H.264
MAX_UNKNOWN = 6


class BadLink(Exception):
    """Tego linku nie da się użyć. Treść jest dla człowieka."""


@dataclass(frozen=True)
class Found:
    platform: str
    title: str
    author: str
    duration: float | None
    thumbnail: str
    films: list  # dane yt-dlp, jeden wpis na każdy film z posta


@dataclass(frozen=True)
class Variant:
    lines: int      # jakość w liniach, tak jak nazywa ją YouTube; 0 to sam dźwięk
    fps: float
    formats: tuple  # obraz i ewentualnie osobny dźwięk
    converts: bool  # czy po pobraniu trzeba zamienić na H.264
    size: int       # bajty do pobrania, 0 gdy nie wiadomo
    minutes: int    # ile mniej więcej potrwa zamiana


# --- rozpoznanie linku ---------------------------------------------------------------------------------------------

def _platform(url):
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or "@" in parts.netloc or ":" in parts.netloc:
        return None
    return next((name for name, hosts in PLATFORMS.items() if any(host == h or host.endswith("." + h) for h in hosts)), None)


def recognise(text):
    """(platforma, link) z wklejonego tekstu, także gdy obok linku jest coś jeszcze."""
    for word in text.split():
        url = re.sub(r"^(?:http://|(?!https://))", "https://", word)
        try:
            platform = _platform(url)
        except ValueError:
            continue
        if platform == "YouTube":
            if not (video := youtube.video_id(url)):
                raise BadLink("To link do kanału albo listy. Wklej link do jednego filmu.")
            url = f"https://www.youtube.com/watch?v={video}"
        if platform:
            return platform, url
    raise BadLink("Wklej link do filmu z YouTube, TikToka, Instagrama albo Facebooka.")


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def _hop(url):
    """Dokąd prowadzi jedno przekierowanie albo None."""
    sources.check_public(url)
    try:
        with urllib.request.build_opener(_Stay).open(urllib.request.Request(url, headers=sources.HEADERS), timeout=20):
            return None
    except urllib.error.HTTPError as answer:
        return urljoin(url, answer.headers["Location"]) if answer.headers.get("Location") else None


def expand(url, hop=_hop):
    """Pełny adres filmu z krótkiego linku „Udostępnij”. Nigdy nie wychodzi poza cztery platformy."""
    for _ in range(5):
        if not SHORTCUT.match(url):
            break
        try:
            url = hop(url)
        except (OSError, sources.BadLink) as error:
            raise youtube.DownloadFailed("Nie udało się otworzyć linku. Sprawdź internet.") from error
        if url and urlsplit(url).path.startswith("/login") and (after := parse_qs(urlsplit(url).query).get("next")):
            url = after[0]
        if not url or not _platform(url):
            raise BadLink("Tego krótkiego linku nie da się otworzyć. Otwórz film w przeglądarce i skopiuj adres z paska.")
    return url


# --- dane filmu ----------------------------------------------------------------------------------------------------

def inspect(text):
    """Czyta dane filmu bez pobierania."""
    platform, url = recognise(text)
    with yt_dlp.YoutubeDL(youtube.options(allowed_extractors=EXTRACTORS, extract_flat="in_playlist")) as ydl:
        address = expand(url)
        info = youtube.call(lambda: ydl.extract_info(address, download=False))
        entries = (info.get("entries") or []) if info.get("_type") == "playlist" else [info]
        films = [ydl.sanitize_info(f, remove_private_keys=True) for f in entries if f and f.get("formats")]
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise youtube.VideoUnavailable("To transmisja na żywo. Wróć, gdy się skończy.")
    if platform != "YouTube":
        films = [f for f in map(_measured, films) if f["formats"]]
    if not films:
        raise youtube.VideoUnavailable("W tym poście nie ma filmu.")
    picture = info.get("thumbnail") or films[0].get("thumbnail") or ""
    if platform == "YouTube":  # adres największej miniatury bywa pusty, a ta istnieje zawsze
        picture = f"https://i.ytimg.com/vi/{info['id']}/mqdefault.jpg"
    length = sum(f.get("duration") or 0 for f in films)
    return Found(platform, clean_title(info.get("title")), info.get("uploader") or info.get("channel") or "", length or None, picture, films)


def _measured(film):
    """Facebook i Instagram nie mówią, jak duże są niektóre pliki i czy mają dźwięk. Wtedy mówi to sam plik."""
    unknown = [f for f in film["formats"] if f.get("vcodec") != "none" and not f.get("height") and "watermark" not in (f.get("format_note") or "")]
    known = [f for f in film["formats"] if f not in unknown]

    def look(f):
        agent = (f.get("http_headers") or {}).get("User-Agent") or sources.HEADERS["User-Agent"]
        try:
            facts = media.probe(f["url"], before=("-protocol_whitelist", "https,tls,tcp", "-rw_timeout", "15000000", "-user_agent", agent))
        except media.MediaError:
            return None
        return {**f, "width": facts["width"], "height": facts["height"], "fps": facts["fps"], "vcodec": facts["video_codec"],
                "acodec": "aac" if facts["has_audio"] else "none", "tbr": facts["bitrate"], "seconds": facts["duration"]}
    with ThreadPoolExecutor(MAX_UNKNOWN) as pool:
        seen = [f for f in pool.map(look, unknown[-MAX_UNKNOWN:]) if f]
    return {**film, "formats": known + seen, "duration": film.get("duration") or next((f["seconds"] for f in seen), None)}


def clean_title(title):
    """Tytuł bez liczby wyświetleń, którą Facebook dokleja na początku."""
    title = re.sub(r"^[^|]*\d[^|]*\b(?:views?|reactions?|shares?|comments?)\b[^|]*\|\s*", "", title or "")
    return " ".join(title.split()) or "Film bez tytułu"


def thumbnail(url, fetch=sources._fetch):
    """Mała miniatura wprost do strony. Czego nie da się odczytać jako obraz, tego nie ma."""
    try:
        content = fetch(url)[1] if url else b""
    except (OSError, ValueError, sources.BadLink):
        return ""
    done = subprocess.run([media.FFMPEG, "-v", "error", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-frames:v", "1", "-vf", "scale=320:-2",
                           "-f", "mjpeg", "pipe:1"], input=content, capture_output=True) if content else None
    return "data:image/jpeg;base64," + base64.b64encode(done.stdout).decode() if done and done.stdout else ""


# --- jakości -------------------------------------------------------------------------------------------------------

def _voiced(f):
    return f.get("acodec") not in (None, "none")


def _lines(f):
    """Szeroki film 3840x1600 to nadal 4K, a pionowy 1080x1920 to 1080p."""
    short, long = sorted((f["width"], f["height"]))
    return max(short, round(long * 9 / 16))


def _best(formats, good):
    """Zostawia pożądane formaty, o ile w ogóle jakieś są."""
    return [f for f in formats if good(f)] or formats


def _pictures(platform, formats, track):
    found = [f for f in formats if f.get("vcodec") not in (None, "none") and f.get("height") and f.get("width")]
    if platform == "YouTube":  # obraz sklejony z dźwiękiem bywa z dubbingiem i nic o tym nie mówi
        found = [f for f in found if not _voiced(f)]
    elif not track:
        found = _best(found, _voiced)
    found = _best(found, lambda f: "watermark" not in (f.get("format_note") or ""))
    found = _best(found, lambda f: f.get("dynamic_range") in (None, "SDR"))
    return _best(found, lambda f: not (f.get("protocol") or "").startswith("m3u8"))


def _track(platform, formats):
    tracks = [f for f in formats if f.get("vcodec") == "none" and _voiced(f)]
    if platform == "YouTube":
        return youtube.original_audio(formats) if tracks else None
    return max(tracks, key=lambda f: (f["acodec"].startswith(("mp4a", "aac")), f.get("abr") or f.get("tbr") or 0), default=None)


def _variant(f, track, seconds):
    parts = [f] if _voiced(f) or not track else [f, track]
    converts = not f["vcodec"].lower().startswith(PLAIN)
    work = f["width"] * f["height"] * (f.get("fps") or 30) * (seconds or 0) / SPEED
    sizes = [youtube.stream_size(p, seconds) for p in parts]
    return Variant(_lines(f), f.get("fps") or 0, tuple(p["format_id"] for p in parts), converts, sum(sizes) if all(sizes) else 0,
                   math.ceil(work / 60) if converts else 0)


def variants(platform, film):
    """Jakości od najlepszej. Przy tej samej jakości wygrywa plik, którego nie trzeba zamieniać."""
    track = _track(platform, film["formats"])
    best = {}
    for f in _pictures(platform, film["formats"], track):
        codec = f["vcodec"].lower()
        # Płynny obraz (50 i 60 klatek) przed zwykłym, a VP9 przed AV1, bo zamienia się szybciej.
        rank = (codec.startswith(PLAIN), (f.get("fps") or 0) > 31, codec.startswith("vp"), f.get("tbr") or 0)
        if (rank[0] or max(f["width"], f["height"]) <= LARGEST) and rank > best.get(_lines(f), ((),))[0]:
            best[_lines(f)] = rank, f
    found = [_variant(f, track, film.get("duration")) for _, (_, f) in sorted(best.items(), reverse=True)]
    return _best(found, lambda v: v.lines >= SMALLEST)


def pick(found, lines):
    """Wybrana jakość, a gdy już jej nie ma, najbliższa niższa."""
    return next((v for v in found if v.lines <= lines), found[-1])


def sound(platform, film):
    """Skąd wziąć sam dźwięk: osobna ścieżka albo film, który go ma. Osobna ścieżka na TikToku to tylko podłożona muzyka."""
    track = _track(platform, film["formats"])
    if track and platform != "TikTok":
        return _only_sound(track, film)
    voiced = [f for f in _pictures(platform, film["formats"], None) if _voiced(f)]
    if voiced:
        return _variant(max(voiced, key=lambda f: f.get("tbr") or 0), None, film.get("duration"))
    return _only_sound(track, film) if track else None


def _only_sound(track, film):
    return Variant(0, 0, (track["format_id"],), False, youtube.stream_size(track, film.get("duration")), 0)
