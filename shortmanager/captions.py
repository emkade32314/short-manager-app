"""Plik z napisami dla ffmpeg (format ASS)."""
from pathlib import Path

from .layout import HEIGHT, WIDTH

FONT, SIZE = "Avenir Next Heavy", 170
HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Napis,{font},{size},&H00FFFFFF,&H00000000,&H80000000,0,1,11,0,8,120,120,{top},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _time(second):
    hundredths = round(second * 100 + 1e-6)
    return f"{hundredths // 360000}:{hundredths // 6000 % 60:02}:{hundredths // 100 % 60:02}.{hundredths % 100:02}"


def _safe(text):
    """W pliku ASS ukośnik i klamry zaczynają polecenia."""
    return " ".join(text.replace("\\", "/").split()).replace("{", "\\{").replace("}", "\\}")


def write(captions, top, path):
    """`captions` to (od, do, tekst), a `top` to wysokość, na której zaczyna się napis."""
    lines = [f"Dialogue: 0,{_time(start)},{_time(end)},Napis,,0,0,0,,{_safe(text)}" for start, end, text in captions]
    Path(path).write_text(HEAD.format(width=WIDTH, height=HEIGHT, font=FONT, size=SIZE, top=top) + "\n".join(lines) + "\n", encoding="utf-8")
