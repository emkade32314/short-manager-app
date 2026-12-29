"""Kto co powiedział i kiedy: słowa z rolek jednego filmu, spisane przez Gemini jednym zapytaniem."""
from pathlib import Path

from . import media

GAP = 1.0  # cisza między kawałkami w nagraniu, żeby słowa z dwóch rolek się nie skleiły
MIME = "audio/ogg"


def clean_sound(source, length):
    """Dźwięk kawałka filmu, zawsze tak samo długi jak jego obraz. Tak samo robi go render, więc czasy słów się zgadzają."""
    return f"{source}aresample=48000:async=1:first_pts=0,apad,atrim=0:{length:.3f}"


def listen(client, video, spans, folder):
    """Dla każdego kawałka (początek, długość) lista słów [początek, koniec, słowo] w sekundach filmu."""
    if not spans or not media.probe(video)["has_audio"]:
        return [[] for _ in spans]
    inputs, graph, starts, total = [], [], [], 0.0
    for i, (start, length) in enumerate(spans):
        inputs += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video)]
        graph.append(f"{clean_sound(f'[{i}:a:0]', length)},apad=pad_dur={GAP},atrim=0:{length + GAP:.3f}[a{i}]")
        starts.append(total)
        total += length + GAP
    graph.append("".join(f"[a{i}]" for i in range(len(spans))) + f"concat=n={len(spans)}:v=0:a=1[mowa]")
    sound = Path(folder) / "mowa.ogg"
    media.run_ffmpeg([*inputs, "-filter_complex", ";".join(graph), "-map", "[mowa]", "-ac", "1", "-ar", "24000",
                      "-c:a", "libopus", "-b:a", "64k", str(sound)])  # przy mocniejszej kompresji Gemini myli przekleństwa z innymi słowami
    heard = client.transcribe(sound.read_bytes(), MIME, total)
    return [[[round(start + s - at, 3), round(start + min(e - at, length), 3), word] for s, e, word in heard if at <= s < at + length]
            for at, (start, length) in zip(starts, spans)]
