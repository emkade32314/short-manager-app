"""Składa gotową rolkę i ją sprawdza."""
import subprocess
from pathlib import Path

from . import captions, media, speech
from .layout import HEIGHT, WIDTH, layout_for

FADE = 0.015        # wygaszenie dźwięku na łączeniach, żeby nie strzelało
MUTE_FADE = 0.01    # to samo na brzegach wyciszonego słowa
DIM_BRIGHT = "lutyuv=y='if(gt(val,80),80+(val-80)*0.3,val)'"  # jasne tło, np. niebo, ściemnia mocniej, bo ginie na nim żółty tytuł
SAMPLE = (96, 54)   # do porównania obrazów wystarczy miniatura
SAME_PICTURE = 25   # średnia różnica jasności (0-255), powyżej której to już inny obraz


class BadReel(Exception):
    """Gotowy plik nie jest tym, co miało wyjść."""


def _muted(mutes):
    """Filtr, który ścisza głos do zera w podanych chwilach."""
    if not mutes:
        return "anull"
    voice = "*".join(f"clip(max({a:.3f}-t,t-{b:.3f})/{MUTE_FADE},0,1)" for a, b in mutes)
    return f"asetnsamples=n=120,volume=eval=frame:volume='{voice}'"


def compose(video, cut, title_picture, out, progress=None):
    """Rolka 2160x3840: film na rozmytym tle, na wierzchu klatka szablonu i napisy. Kawałki łączą się bez przerwy."""
    film = media.probe(video)
    look = layout_for(film["width"], film["height"])
    cuts, inputs, graph, folder = cut.pieces, [], [], Path(title_picture).resolve().parent
    for i, (start, length) in enumerate(cuts):
        inputs += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(Path(video).resolve())]
        sound = speech.clean_sound(f"[{i}:a:0]" if film["has_audio"] else "anullsrc=r=48000,", length)
        graph += [f"[{i}:v:0]setpts=PTS-STARTPTS,fps={film['fps']:g},setsar=1[v{i}]",
                  f"{sound},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                  f"afade=t=in:d={FADE},afade=t=out:st={length - FADE:.3f}:d={FADE}[a{i}]"]
    graph += [
        "".join(f"[v{i}][a{i}]" for i in range(len(cuts))) + f"concat=n={len(cuts)}:v=1:a=1[film][glos]",
        f"[glos]{_muted(cut.mutes)}[dzwiek]",
        "[film]split=2[b][f]",
        "[b]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=9,"
        f"eq=brightness=-0.16:saturation=0.85,{DIM_BRIGHT},scale={WIDTH}:{HEIGHT}:flags=bicubic[tlo]",
        f"[f]scale={look.scaled[0]}:{look.scaled[1]},crop={look.visible[0]}:{look.visible[1]}[srodek]",
        "[tlo][srodek]overlay=(W-w)/2:(H-h)/2[obraz]",
        f"[{len(cuts)}:v]format=rgba[tytul]",
        f"[obraz][tytul]overlay=0:0:alpha=premultiplied:eof_action=repeat,setsar=1,format=yuv420p{',ass=napisy.ass' if cut.captions else ''}[gotowe]",
    ]
    if cut.captions:
        captions.write(cut.captions, look.captions_top, folder / "napisy.ass")
    out = Path(out).resolve()
    try:
        media.run_ffmpeg([*inputs, "-i", str(Path(title_picture).resolve()), "-filter_complex", ";".join(graph), "-map", "[gotowe]", "-map", "[dzwiek]",
                          "-c:v", "h264_videotoolbox", "-b:v", "30M", "-profile:v", "high", "-c:a", "aac", "-b:a", "320k",
                          "-movflags", "+faststart", str(out)], duration=cut.length, progress=progress, cwd=folder)
    except BaseException:
        out.unlink(missing_ok=True)
        raise


def check(reel, video, cut):
    """Ostatnia kontrola: rozmiar, długość, dźwięk i czy rolka zaczyna się od tego ujęcia, na którym rozpoznano Pateca."""
    info, film = media.probe(reel), media.probe(video)
    if (info["width"], info["height"]) != (WIDTH, HEIGHT) or not info["has_audio"]:
        raise BadReel("Gotowy plik ma zły rozmiar albo nie ma dźwięku.")
    if abs(info["duration"] - cut.length) > 0.3:
        raise BadReel("Gotowa rolka ma inną długość niż powinna.")
    look = layout_for(film["width"], film["height"])
    for after in (0.0, 0.5):
        wanted = _sample(video, cut.pieces[0][0] + after, look.source_crop)
        got = _sample(reel, after, look.reel_crop)
        if sum(abs(a - b) for a, b in zip(wanted, got)) / len(wanted) > SAME_PICTURE:
            raise BadReel("Zły początek: gotowa rolka zaczyna się od innego ujęcia niż wybrane.")


def _sample(video, second, crop):
    done = subprocess.run([media.FFMPEG, "-v", "error", "-nostdin", "-ss", f"{second:.3f}", "-i", str(video), "-frames:v", "1",
                           "-vf", f"crop={crop},scale={SAMPLE[0]}:{SAMPLE[1]}:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
    if len(done.stdout) != SAMPLE[0] * SAMPLE[1]:
        raise BadReel("Nie da się odczytać klatki z gotowej rolki.")
    return done.stdout
