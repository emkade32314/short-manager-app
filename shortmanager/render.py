"""Składa gotową rolkę, sprawdza ją i zapisuje w folderze użytkownika."""
import os
import shutil
import subprocess
from pathlib import Path

from . import media, titles
from .layout import HEIGHT, WIDTH, layout_for
from .places import volume_ready

FADE = 0.015        # wygaszenie dźwięku na łączeniach, żeby nie strzelało
SAMPLE = (96, 54)   # do porównania obrazów wystarczy miniatura
SAME_PICTURE = 25   # średnia różnica jasności (0-255), powyżej której to już inny obraz


class FolderUnavailable(Exception):
    """Folder na rolki jest teraz niedostępny. Rolka zostaje na dysku roboczym."""


class BadReel(Exception):
    """Gotowy plik nie jest tym, co miało wyjść."""


def pieces(opening):
    """Kawałki filmu w kolejności, w jakiej widz je zobaczy: (początek, długość)."""
    parts = [opening["hook"], opening] if opening["hook"] else [opening]
    return [(p["start_s"], p["end_s"] - p["start_s"]) for p in parts]


def compose(video, opening, title_picture, out, progress=None):
    """Rolka 2160x3840: film na rozmytym tle, na wierzchu klatka szablonu. Wstawka i moment łączą się bez przerwy."""
    film = media.probe(video)
    look = layout_for(film["width"], film["height"])
    cuts, inputs, graph = pieces(opening), [], []
    for i, (start, length) in enumerate(cuts):
        inputs += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video)]
        sound = f"[{i}:a:0]aresample=48000:async=1:first_pts=0," if film["has_audio"] else "anullsrc=r=48000,"
        graph += [f"[{i}:v:0]setpts=PTS-STARTPTS,fps={film['fps']:g},setsar=1[v{i}]",
                  f"{sound}aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=0:{length:.3f},"
                  f"afade=t=in:d={FADE},afade=t=out:st={length - FADE:.3f}:d={FADE}[a{i}]"]
    graph += [
        "".join(f"[v{i}][a{i}]" for i in range(len(cuts))) + f"concat=n={len(cuts)}:v=1:a=1[film][dzwiek]",
        "[film]split=2[b][f]",
        "[b]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=9,"
        f"scale={WIDTH}:{HEIGHT}:flags=bicubic,eq=brightness=-0.16:saturation=0.85[tlo]",
        f"[f]scale={look.scaled[0]}:{look.scaled[1]},crop={look.visible[0]}:{look.visible[1]}[srodek]",
        "[tlo][srodek]overlay=(W-w)/2:(H-h)/2[obraz]",
        f"[{len(cuts)}:v]format=rgba[tytul]",
        "[obraz][tytul]overlay=0:0:alpha=premultiplied:eof_action=repeat,setsar=1,format=yuv420p[gotowe]",
    ]
    out = Path(out)
    try:
        media.run_ffmpeg([*inputs, "-i", str(title_picture), "-filter_complex", ";".join(graph), "-map", "[gotowe]", "-map", "[dzwiek]",
                          "-c:v", "h264_videotoolbox", "-b:v", "30M", "-profile:v", "high", "-c:a", "aac", "-b:a", "320k",
                          "-movflags", "+faststart", str(out)], duration=sum(length for _, length in cuts), progress=progress)
    except BaseException:
        out.unlink(missing_ok=True)
        raise


def check(reel, video, opening):
    """Ostatnia kontrola: rozmiar, długość, dźwięk i czy rolka zaczyna się od tego ujęcia, na którym rozpoznano Pateca."""
    info, film = media.probe(reel), media.probe(video)
    cuts = pieces(opening)
    if (info["width"], info["height"]) != (WIDTH, HEIGHT) or not info["has_audio"]:
        raise BadReel("Gotowy plik ma zły rozmiar albo nie ma dźwięku.")
    if abs(info["duration"] - sum(length for _, length in cuts)) > 0.3:
        raise BadReel("Gotowa rolka ma inną długość niż powinna.")
    look = layout_for(film["width"], film["height"])
    for after in (0.0, 0.5):
        wanted = _sample(video, cuts[0][0] + after, look.source_crop)
        got = _sample(reel, after, look.reel_crop)
        if sum(abs(a - b) for a, b in zip(wanted, got)) / len(wanted) > SAME_PICTURE:
            raise BadReel("Zły początek: gotowa rolka zaczyna się od innego ujęcia niż wybrane.")


def _sample(video, second, crop):
    done = subprocess.run([media.FFMPEG, "-v", "error", "-nostdin", "-ss", f"{second:.3f}", "-i", str(video), "-frames:v", "1",
                           "-vf", f"crop={crop},scale={SAMPLE[0]}:{SAMPLE[1]}:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
    if len(done.stdout) != SAMPLE[0] * SAMPLE[1]:
        raise BadReel("Nie da się odczytać klatki z gotowej rolki.")
    return done.stdout


# --- zapis do folderu użytkownika -----------------------------------------------------------------------------------

def folder_ready(folder):
    return bool(folder) and volume_ready(folder) and Path(folder).is_dir()


def deliver(reel, folder, title):
    """Przenosi rolkę do folderu użytkownika i zwraca jej nową ścieżkę. Zajęta nazwa dostaje numer, nic nie jest nadpisywane."""
    if not folder_ready(folder):
        raise FolderUnavailable("Folder na rolki jest niedostępny.")
    reel, folder = Path(reel), Path(folder)
    name = titles.file_name(title)
    part = folder / f".{reel.stem}.part"
    try:
        _copy(reel, part)
        if part.stat().st_size != reel.stat().st_size:
            raise OSError("niepełna kopia")
        number = 1
        while (target := folder / f"{name}{f' ({number})' if number > 1 else ''}.mp4").exists():
            number += 1
        part.rename(target)
    except OSError as error:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise FolderUnavailable(f"Zapis do folderu na rolki się nie udał: {error.strerror or error}") from error
    reel.unlink()
    return target


def _copy(source, target):
    with open(source, "rb") as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
        dst.flush()
        os.fsync(dst.fileno())
