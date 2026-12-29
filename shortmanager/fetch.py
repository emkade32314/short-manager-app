"""Pobranie wybranego wariantu i doprowadzenie go do zwykłego pliku: MP4 z H.264 albo sam dźwięk."""
import shutil
from pathlib import Path

import yt_dlp

from . import links, media, youtube

PICTURE = ["h264_videotoolbox", "-q:v", "75", "-profile:v", "high", "-pix_fmt", "yuv420p"]  # VMAF 98,7 przy 4K
SOUND = ["aac", "-b:a", "256k"]
SOUNDS = {"m4a": ("aac", SOUND), "mp3": ("mp3", ["libmp3lame", "-b:a", "320k"]), "wav": ("pcm_s16le", ["pcm_s16le"])}
KINDS = ("mp4", *SOUNDS)
SPARE = 1e9             # tyle miejsca zawsze zostaje na dysku
WAV = 200_000           # bajty na sekundę największego pliku z dźwiękiem


class BadFile(Exception):
    """Zamiana się skończyła, ale plik nie jest tym, co miało wyjść."""


def fetch(platform, film, kind, lines, folder, progress, stage):
    """Gotowy plik w `folder`. `stage("converting")` mówi, że pobieranie się skończyło i trwa zamiana."""
    folder = Path(folder)
    if kind == "mp4":
        variant = links.pick(links.variants(platform, film), lines)
    elif not (variant := links.sound(platform, film)):
        raise youtube.VideoUnavailable("Ten film nie ma dźwięku.")
    _check_space(variant, kind, film.get("duration") or 0, folder)
    source = Path(_download(platform, film, variant, folder, progress))
    facts = media.probe(source, need_video=kind == "mp4")
    if film.get("duration") and facts["duration"] < film["duration"] - max(5, film["duration"] * 0.02):
        source.unlink()
        raise youtube.DownloadFailed("Pobrany plik jest niepełny.")
    return _convert(source, facts, kind, folder / f"gotowe.{kind}", progress, stage)


def _check_space(variant, kind, seconds, folder):
    """Przez chwilę obok siebie leżą: osobny obraz i dźwięk, plik złączony, a na końcu zamieniony."""
    needed = variant.size * (4 if variant.converts else 2.2) + (0 if kind == "mp4" else WAV * seconds) + SPARE
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise youtube.NotEnoughSpace(f"Potrzeba ok. {needed / 1e9:.0f} GB, wolne jest {free / 1e9:.0f} GB.")


def _download(platform, film, variant, folder, progress):
    done, totals = {}, {}
    if len(variant.formats) > 1:
        youtube.forget_sound(folder, "zrodlo", variant.formats[1])
    elif not variant.lines:
        for file in folder.glob("zrodlo.*"):
            file.unlink()

    def hook(event):
        if event["status"] in ("downloading", "finished"):
            done[event["filename"]] = event.get("downloaded_bytes") or 0
            totals[event["filename"]] = event.get("total_bytes") or event.get("total_bytes_estimate") or 0
            progress(min(1.0, sum(done.values()) / (variant.size or sum(totals.values()) or 1e12)))

    chunks = {"http_chunk_size": 10 << 20} if platform == "YouTube" else {}  # inaczej YouTube zwalnia
    options = youtube.options(format="+".join(variant.formats), merge_output_format="mkv" if variant.converts else "mp4",
                              outtmpl=str(folder / "zrodlo.%(ext)s"), progress_hooks=[hook], **chunks)
    with yt_dlp.YoutubeDL(options) as ydl:
        youtube.call(lambda: ydl.process_ie_result(film, download=True))
    found = [p for p in folder.iterdir() if p.stem == "zrodlo" and p.suffix not in (".part", ".ytdl")]
    if not found:
        raise youtube.DownloadFailed("Platforma nie oddała pliku.")
    return max(found, key=lambda p: p.stat().st_mtime)


def _convert(source, facts, kind, target, progress, stage):
    """Zamienia tylko to, co trzeba. Obraz H.264 i dźwięk AAC przechodzą bez straty jakości."""
    if kind == "mp4":
        plain, quiet = facts["video_codec"] == "h264", facts["audio_codec"] in (None, "aac", "mp3")
        if plain and quiet and source.suffix == ".mp4":
            return source.rename(target)
        even = ["-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2"] if facts["width"] % 2 or facts["height"] % 2 else []
        streams = ["-map", "0:v:0", "-map", "0:a:0?", "-c:v", *(["copy"] if plain else [*PICTURE, *even]), "-c:a", *(["copy"] if quiet else SOUND)]
    else:
        codec, encoder = SOUNDS[kind]
        streams = ["-map", "0:a:0", "-c:a", *(["copy"] if facts["audio_codec"] == codec else encoder)]
    stage("converting")
    fast = ["-movflags", "+faststart"] if kind in ("mp4", "m4a") else []
    media.run_ffmpeg(["-hwaccel", "videotoolbox", "-i", str(source), *streams, *fast, str(target)], duration=facts["duration"], progress=progress)
    _check(target, facts, kind)
    source.unlink()
    return target


def _check(target, source, kind):
    try:
        got = media.probe(target, need_video=kind == "mp4")
    except media.MediaError as error:
        raise BadFile("Zamieniony plik jest pusty albo uszkodzony.") from error
    if abs(got["duration"] - source["duration"]) > max(1, source["duration"] * 0.01):
        raise BadFile("Zamieniony plik ma inną długość niż film.")
    if kind == "mp4" and (got["video_codec"] != "h264" or got["has_audio"] != source["has_audio"]):
        raise BadFile("Zamieniony plik nie ma właściwego obrazu albo dźwięku.")
