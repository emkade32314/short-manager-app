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


def probe(path):
    """Podstawowe dane pliku. Czyta nagłówek przez ffmpeg, bo ffprobe nie jest dołączony."""
    text = subprocess.run([FFMPEG, "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True, text=True).stderr
    length = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    stream = re.search(r"Stream #.*Video: (\w+).*?, (\d{2,5})x(\d{2,5})", text)
    if not length or not stream:
        raise MediaError(f"To nie jest czytelny plik wideo: {text.strip()[-300:]}")
    hours, minutes, seconds = length.groups()
    fps = re.search(r"([\d.]+) fps", text)
    return {
        "duration": int(hours) * 3600 + int(minutes) * 60 + float(seconds),
        "video_codec": stream[1], "width": int(stream[2]), "height": int(stream[3]),
        "fps": float(fps[1]) if fps else 25.0,
        "has_audio": bool(re.search(r"Stream #.*Audio:", text)),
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


def overview(video, out_dir, every=5.0, width=640, crop=None):
    """Klatki z całego filmu, mniej więcej co `every` sekund, w jednym szybkim przebiegu: {sekunda: plik}.

    Bierze tylko klatki kluczowe, więc sekundy są takie, jakie wypadną, a nie co do ułamka równe.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    look = f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{every})'," + (f"crop={crop}," if crop else "") + f"scale={width}:-2,showinfo"
    cmd = [FFMPEG, "-y", "-hide_banner", "-nostdin", "-nostats", "-skip_frame", "nokey", "-i", str(video), "-an", "-vf", look,
           "-fps_mode", "passthrough", "-q:v", "4", str(out_dir / "p%06d.jpg")]
    log = subprocess.run(cmd, capture_output=True, text=True, errors="replace").stderr
    times = [round(float(t), 3) for t in re.findall(r"Parsed_showinfo.*?pts_time:\s*([\d.]+)", log)]
    files = {t: out_dir / f"p{number:06d}.jpg" for number, t in enumerate(times, 1)}
    return {t: path for t, path in files.items() if path.exists()}


def quietest(video, start, end, default=None):
    """Najcichsza chwila w przedziale: tam cięcie nie rozrywa słowa. Bez dźwięku oddaje `default` albo środek."""
    start = max(0.0, start)
    rate, step = 8000, 200  # próbki 8 kHz, okna po 25 ms
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(video),
           "-map", "0:a:0?", "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    samples = array("h", raw[:len(raw) // 2 * 2])
    levels = [sum(s * s for s in samples[i:i + step]) for i in range(0, len(samples) - step + 1, step)]
    middle = (start + end) / 2 if default is None else default
    if len(levels) < 3:
        return middle
    smooth = {start + (i + 0.5) * step / rate: sum(levels[max(0, i - 1):i + 2]) for i in range(len(levels))}
    return round(min(smooth, key=lambda t: (smooth[t], abs(t - middle))), 3)
