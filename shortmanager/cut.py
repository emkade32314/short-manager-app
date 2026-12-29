"""Rozkład jednej rolki: z których kawałków filmu się składa, gdzie jest wyciszona i jakie ma napisy.

Wszystkie czasy liczą się tylko tutaj. Render wykonuje gotowy rozkład, więc obraz, dźwięk i napisy nie mogą się rozjechać.
"""
import math
import re
from dataclasses import dataclass

from . import media, titles

PAUSE = 0.6        # krótsze przerwy to zwykły oddech
MARGIN = 0.15      # tyle ciszy zostaje po obu stronach cięcia
QUIETER = 10**1.2  # pauza jest o 12 dB cichsza od zwykłego poziomu rolki, więc szum w tle nie przeszkadza
SHORTEST_CUT = 0.25
FACE = 2.5         # początek rolki ze sprawdzoną twarzą Pateca jest nietykalny
ENDING = 0.4       # koniec też, bo PART 1 ma się urwać dokładnie tam, gdzie miał

MAX_WORDS, MAX_CHARS, MAX_TIME = 4, 22, 2.4
MIN_TIME = 0.5
BLINK = 0.25       # krótszej przerwy między napisami nie widać, tylko miga
LONGEST_WORD = 1.2  # Gemini przeciąga ostatnie słowo przed pauzą aż do następnego
LONGEST_CURSE = 1.5


@dataclass(frozen=True)
class Cut:
    pieces: tuple         # (początek w filmie, długość) w kolejności, w jakiej zobaczy je widz
    mutes: tuple = ()     # (od, do) w sekundach rolki
    captions: tuple = ()  # (od, do, tekst) w sekundach rolki

    @property
    def length(self):
        return sum(length for _, length in self.pieces)


def pieces(opening):
    """Wstawka i moment bez żadnych zmian: (początek, długość)."""
    parts = [opening["hook"], opening] if opening["hook"] else [opening]
    return [(p["start_s"], p["end_s"] - p["start_s"]) for p in parts]


def pauses(levels, start, step=media.LEVEL):
    """Przerwy w dźwięku, który zaczyna się w sekundzie `start`: [(od, do), ...]."""
    limit = sorted(levels)[len(levels) // 2] / QUIETER if levels else 0
    found, since = [], None
    for i, level in enumerate([*levels, limit]):
        if level < limit:
            since = i if since is None else since
        elif since is not None:
            if (i - since) * step >= PAUSE - 1e-6:
                found.append((round(start + since * step + MARGIN, 3), round(start + i * step - MARGIN, 3)))
            since = None
    return found


def plan(opening, words=None, quiet=(), fps=25, *, captions=False, curses=False):
    """Gotowy rozkład. `words` to słowa każdego kawałka z `pieces`, a `quiet` to pauzy w samym momencie."""
    parts = pieces(opening)
    words = words or [[] for _ in parts]
    kept, mutes, shown, at = [], [], [], 0.0
    for number, ((start, length), said) in enumerate(zip(parts, words)):
        own = [(start, length)]
        if number == len(parts) - 1:
            silent = [(a, b) for a, b in quiet if not any(a < word[0] < b for word in said)]
            own = _without(start, length, silent, fps, max(ENDING, FACE - at))
        if curses:
            mutes += [(max(0.0, at + _moved(own, s - 0.02)), at + _moved(own, min(e, s + LONGEST_CURSE) + 0.04))
                      for s, e, word in said if titles.is_curse(word)]
        if captions:
            spoken = [(_moved(own, s), _moved(own, min(e, s + LONGEST_WORD)), word) for s, e, word in said if any(map(str.isalnum, word))]
            shown += [(at + s, at + e, text) for s, e, text in _captions(spoken, sum(piece[1] for piece in own))]
        kept += own
        at += sum(piece[1] for piece in own)
    return Cut(tuple(kept), tuple(mutes), tuple(shown))


def _without(start, length, silent, fps, untouched):
    """Kawałki, które zostają po wycięciu ciszy. Mają pełną liczbę klatek, żeby dźwięk nie uciekał obrazowi."""
    kept, begin, end = [], start, start + length
    for a, b in silent:
        a, b = max(a, start + untouched), min(b, end - ENDING)
        if b - a >= SHORTEST_CUT:
            kept.append((begin, math.ceil((a - begin) * fps - 1e-6) / fps))
            begin = b
    return [*kept, (begin, end - begin)]


def _moved(kept, second):
    """Która to sekunda, gdy zostają tylko te kawałki. Chwila z wyciętej ciszy trafia w miejsce cięcia."""
    passed = 0.0
    for begin, length in kept:
        if second <= begin + length:
            return passed + max(0.0, second - begin)
        passed += length
    return passed


def _captions(spoken, length):
    """Krótkie napisy, najwyżej kilka słów naraz, łamane po zdaniu i po pauzie."""
    groups = []
    for word in spoken:
        now = groups[-1] if groups else []
        text = " ".join(w for *_, w in [*now, word])
        full = len(now) >= MAX_WORDS or len(text) > MAX_CHARS or now and (word[1] - now[0][0] > MAX_TIME or word[0] - now[-1][1] > PAUSE)
        if not now or full or now[-1][2].endswith((".", "!", "?", "…")) or (now[-1][2].endswith(",") and len(now) > 1):
            groups.append([word])
        else:
            now.append(word)
    shown = []
    for group, following in zip(groups, [*groups[1:], None]):
        limit = following[0][0] if following else length
        start, end = group[0][0], max(group[-1][1], group[0][0] + MIN_TIME)
        end = limit if end > limit or (following and limit - end < BLINK) else end
        if end - start >= 0.1:
            shown.append((start, end, titles.censor(re.sub(r"([.,!?…])(?=[^\W\d])", r"\1 ", " ".join(w for *_, w in group))).rstrip(".,")))
    return shown
