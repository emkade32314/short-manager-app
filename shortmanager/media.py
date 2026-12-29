"""Praca z plikami wideo przez ffmpeg."""
import re
import subprocess
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FFMPEG = str(Path(__file__).resolve().parent.parent / "bin" / "ffmpeg")


class MediaError(Exception):
    """ffmpeg nie poradził sobie z plikiem."""


class Cancelled(Exception):
    """Praca przerwana na życzenie (usunięty film albo zamykany program)."""


def run_ffmpeg(args, *, duration=None, progress=None, cwd=None):
    """Uruchamia ffmpeg. Postęp (0..1) jest liczony z czasu gotowego filmu.

    `progress` może rzucić Cancelled: wtedy ffmpeg jest zatrzymywany.
    """
    cmd = [FFMPEG, "-y", "-hide_banner", "-nostdin", "-loglevel", "error", "-progress", "pipe:1", "-nostats", *args]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd) as proc:
        with ThreadPoolExecutor(1) as pool:
            errors = pool.submit(proc.stderr.read)
            try:
                for line in proc.stdout:
                    if progress and duration and line.startswith("out_time_us=") and line[12:].strip().isdigit():
                        progress(min(1.0, int(line[12:]) / 1e6 / duration))
            except BaseException:
                proc.kill()
                raise
            stderr = errors.result()
        if proc.wait():
            raise MediaError(stderr.strip()[-1500:] or f"ffmpeg zakończył się kodem {proc.returncode}")


PICTURE = r"Stream #.*Video: (\w+).*?, (\d{2,5})x(\d{2,5})"


def _describe(path, before=()):
    """Opis pliku z nagłówka. Robi go ffmpeg, bo ffprobe nie jest dołączony."""
    return subprocess.run([FFMPEG, "-hide_banner", "-nostdin", *before, "-i", str(path)], capture_output=True, text=True).stderr


def picture_size(path):
    """Szerokość i wysokość obrazka, także TIFF z After Effects, który nie ma długości."""
    found = re.search(PICTURE, _describe(path))
    if not found:
        raise MediaError("To nie jest czytelny obrazek.")
    return int(found[2]), int(found[3])


def probe(path, before=(), need_video=True):
    """Podstawowe dane filmu albo dźwięku."""
    text = _describe(path, before)
    length = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    stream = re.search(PICTURE, text)
    sound = re.search(r"Stream #.*Audio: (\w+)", text)
    if not length or not (stream or sound) or (need_video and not stream):
        raise MediaError(f"To nie jest czytelny plik: {text.strip()[-300:]}")
    hours, minutes, seconds = length.groups()
    fps, bitrate = re.search(r"([\d.]+) fps", text), re.search(r"bitrate: (\d+) kb/s", text)
    return {
        "duration": int(hours) * 3600 + int(minutes) * 60 + float(seconds),
        "video_codec": stream and stream[1], "width": int(stream[2]) if stream else 0, "height": int(stream[3]) if stream else 0,
        "fps": float(fps[1]) if fps else 25.0, "bitrate": int(bitrate[1]) if bitrate else 0,
        "has_audio": bool(sound), "audio_codec": sound and sound[1],
    }


def frames(video, times, out_dir, width=640, crop=None):
    """Klatki JPEG z podanych sekund, opcjonalnie przycięte. Sekundy poza filmem są pomijane."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    look = (f"crop={crop}," if crop else "") + f"scale={width}:-2"

    def grab(second):
        target = out_dir / f"{second:010.2f}.jpg"
        cmd = [FFMPEG, "-y", "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{second:.3f}", "-i", str(video),
               "-frames:v", "1", "-vf", look, "-q:v", "4", str(target)]
        subprocess.run(cmd, capture_output=True)
        return second, target

    with ThreadPoolExecutor(4) as pool:
        return {second: path for second, path in pool.map(grab, times) if path.exists() and path.stat().st_size}


LEVEL = 0.025  # głośność mierzona w oknach po 25 ms


def levels(video, start, length):
    """Energia dźwięku w kolejnych oknach. Film bez dźwięku daje pustą listę."""
    rate, step = 8000, round(8000 * LEVEL)
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video),
           "-map", "0:a:0?", "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    samples = array("h", raw[:len(raw) // 2 * 2])
    return [sum(s * s for s in samples[i:i + step]) for i in range(0, len(samples) - step + 1, step)]


def quietest(video, start, end, default=None):
    """Najcichsza chwila w przedziale: tam cięcie nie rozrywa słowa. Bez dźwięku oddaje `default` albo środek."""
    start = max(0.0, start)
    loud = levels(video, start, end - start)
    middle = (start + end) / 2 if default is None else default
    if len(loud) < 3:
        return middle
    smooth = {start + (i + 0.5) * LEVEL: sum(loud[max(0, i - 1):i + 2]) for i in range(len(loud))}
    return round(min(smooth, key=lambda t: (smooth[t], abs(t - middle))), 3)
