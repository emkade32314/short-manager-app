"""Pilnuje, żeby każda rolka zaczynała się od twarzy Pateca.

Najpierw komputer sam szuka na klatkach dużych twarzy (szybko i bez limitów). Potem zbliżenie największej z nich Gemini
porównuje z bazą zdjęć, a drugi model to potwierdza. Każda wątpliwość oznacza „to nie on”.
"""
import json
import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gemini, media
from .places import TOOLS

HELPER = str(TOOLS / "helper")
MIN_FACE = 0.14                        # najmniejsza wysokość twarzy względem kadru
MIN_SCORE = 8
FRAME_WIDTH = 960                      # tyle wystarcza, żeby małe twarze były wyraźne na zbliżeniu
MIN_LEN = 25                           # rolka po przesunięciu początku nie może być krótsza
HOOK_MIN, HOOK_MAX = 2.5, 4.5
BATCH = 90                             # klatek w jednym zapytaniu, bo darmowy klucz ma mało zapytań dziennie
COMPANY = 30                           # tyle innych twarzy z filmu jest w każdym zapytaniu, patrz _is_patec
HOOK_POINTS = (0.5, 1, 2)              # w tych sekundach wstawki też musi być widać Pateca
LOOK_EVERY = 3.0                       # co ile sekund szukać w całym filmie ujęć na wstawki
HOOK_ROUNDS = 3                        # ile kandydatek sprawdzić dla jednej rolki, zanim się poddamy
MAX_PHOTOS = 24                        # tyle zdjęć wzorcowych idzie w jednym zapytaniu
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}

PROMPT = """Na początku są zdjęcia wzorcowe jednej osoby: Kuby Pateca. Potem ponumerowane ujęcia z filmu: po lewej zbliżenie jednej twarzy, po prawej cały kadr, z którego pochodzi.

Dla każdego ujęcia porównaj WYŁĄCZNIE twarz ze zbliżenia po lewej ze zdjęciami wzorcowymi: kształt żuchwy, brwi, nos, usta, linię włosów, wiek. Ubranie, czapka, kask, okulary i miejsce niczego nie dowodzą.
W filmie są też jego koledzy, podobni wiekiem i strojem. Domyślna odpowiedź to: nie on. Zmień ją tylko, gdy rysy naprawdę się zgadzają.

Zwróć tablicę JSON, jeden wpis na każde ujęcie:
[{"nr": 1, "rysy": "co się zgadza albo nie, do 8 słów", "patec": true, "score": 9, "zaslonieta": false}]
"score": 1-10, na ile jesteś pewny swojej odpowiedzi.
"zaslonieta": true, gdy twarz jest rozmazana, odwrócona, w cieniu albo zakryta napisem, grafiką lub rzeczą, albo gdy na kadrze jest doklejony przycisk, reklama lub wielki napis. Zwykłe napisy z dialogiem na dole nie przeszkadzają."""

# Drugi model dzieli ujęcia na grupy, zamiast opisywać każde. Przy opisach gemini-3.1-flash-lite potrafił przepisać
# to samo „to nie on” do wszystkich ujęć i film kończył się bez jednej rolki. Podział wymaga porównania ujęć ze sobą.
CONFIRM = """Na początku są zdjęcia wzorcowe jednej osoby: Kuby Pateca. Potem ponumerowane ujęcia z filmu: po lewej zbliżenie jednej twarzy, po prawej cały kadr, z którego pochodzi.

Podziel ujęcia na grupy według tego, czyja twarz jest na zbliżeniu po lewej. Porównuj ją ze zdjęciami wzorcowymi: kształt żuchwy, brwi, nos, usta, linię włosów, wiek. Ubranie, czapka, kask, okulary i miejsce niczego nie dowodzą.
W filmie są też jego koledzy, podobni wiekiem i strojem. Do grupy "patec" daj tylko te ujęcia, na których na pewno jest Kuba Patec.

Zwróć JSON, każdy numer dokładnie w jednej grupie:
{"patec": [numery], "ktos_inny": [numery], "nie_wiadomo": [numery]}"""


class NoPhotos(Exception):
    """Baza zdjęć jest pusta, więc nie ma z czym porównywać."""


def photos(folder):
    """Zdjęcia wzorcowe z bazy, po kolei."""
    return sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in IMAGES and not p.name.startswith("."))


def detect_faces(paths):
    """Twarze na klatkach jako ułamki kadru, w kolejności plików."""
    if not paths:
        return []
    done = subprocess.run([HELPER, "faces", *map(str, paths)], capture_output=True, text=True, check=True)
    return [entry["faces"] for entry in json.loads(done.stdout)]


def closeup(frame, face, out):
    """Obraz dla Gemini: po lewej zbliżenie twarzy, po prawej cały kadr."""
    size = media.probe(frame)
    width, height = size["width"], size["height"]
    side = min(width, height, max(face["h"] * height, face["w"] * width) * 1.7)
    x = min(max(0, (face["x"] + face["w"] / 2) * width - side / 2), width - side)
    y = min(max(0, (face["y"] + face["h"] / 2) * height - side / 2), height - side)
    media.run_ffmpeg(["-i", str(frame), "-filter_complex",
                      f"[0]crop={side:.0f}:{side:.0f}:{x:.0f}:{y:.0f},scale=640:640[twarz];[0]scale=-2:640[kadr];[twarz][kadr]hstack",
                      "-frames:v", "1", "-q:v", "4", str(out)])
    return out


def _steps(start, end, step):
    count = math.floor((end - start) / step + 1e-6)
    return [round(start + i * step, 3) for i in range(count + 1)] if end >= start else []


def _with_big_face(frames, detect):
    """{sekunda: (największa twarz, klatka)} dla klatek, na których widz zobaczy dużą twarz."""
    seconds = sorted(frames)
    found = {}
    for second, faces in zip(seconds, detect([frames[s] for s in seconds])):
        face = max(faces, key=lambda f: f["h"], default=None)
        if face and face["h"] >= MIN_FACE and face["x"] > -0.05 and face["x"] + face["w"] < 1.05:
            found[second] = (face, frames[second])
    return found


def opens_with_face(reel, crop, tmp, grab=media.frames, detect=detect_faces):
    """Czy gotowa rolka naprawdę zaczyna się od dużej twarzy: w pierwszej klatce i pół sekundy później."""
    return len(_with_big_face(grab(reel, [0, 0.5], tmp, width=FRAME_WIDTH, crop=crop), detect)) == 2


class Openings:
    """Szuka początków dla wszystkich rolek z jednego filmu naraz, żeby zużyć jak najmniej zapytań do Gemini."""

    def __init__(self, client, refs_dir, video, duration, tmp, *, visible, closeup=closeup, detect=detect_faces,
                 grab=media.frames, quiet=media.quietest):
        known = photos(refs_dir)
        if not known:
            raise NoPhotos("Baza zdjęć Pateca jest pusta. Dodaj zdjęcia w Ustawieniach.")
        self.client, self.video, self.duration, self.tmp, self.visible = client, video, duration, Path(tmp), visible
        self.closeup, self.detect, self.grab, self.quiet = closeup, detect, grab, quiet
        self.everywhere = self.company = {}
        self.refs = [gemini.text("Zdjęcia wzorcowe: Kuba Patec.")] + [gemini.image(p) for p in known[:MAX_PHOTOS]]

    def find_all(self, shorts, progress=lambda done: None):
        """Początek dla każdej rolki albo None, gdy nie ma pewnego ujęcia Pateca."""
        if not shorts:
            return []
        spans = [self._trim(short) for short in shorts]
        self.everywhere = self._big_faces(_steps(5, self.duration - 10, LOOK_EVERY))
        seconds = sorted(self.everywhere)
        self.company = {t: self.everywhere[t] for t in seconds[::max(1, math.ceil(len(seconds) / COMPANY))]}
        progress(0.4)
        found = self._from_moments(shorts, spans)
        progress(0.5)
        missing = [i for i, opening in enumerate(found) if not opening]
        if missing:
            hooks = self._hooks([spans[i] for i in missing], progress)
            for i, hook in zip(missing, hooks):
                if hook:
                    found[i] = {"kind": "cold_open", "start_s": spans[i][0], "end_s": spans[i][1], "hook": hook}
        progress(1.0)
        return found

    def _trim(self, short):
        """Przesuwa cięcia do najbliższej ciszy. Styk PART 1 i PART 2 zostaje nietknięty."""
        start, end = short["start_s"], short["end_s"]
        if short.get("part") != "PART 2":
            start = self.quiet(self.video, start - 0.8, start + 0.2, default=start)
        if short.get("part") != "PART 1":
            end = min(self.duration, self.quiet(self.video, end - 0.2, end + 1.2, default=end))
        return start, end

    # --- rozpoznawanie -------------------------------------------------------------------------------------------

    def _big_faces(self, times):
        return _with_big_face(self.grab(self.video, sorted(times), self.tmp, width=FRAME_WIDTH, crop=self.visible), self.detect)

    def _is_patec(self, big):
        """Sekundy, w których na pierwszym planie na pewno jest Patec: tak twierdzą dwa różne modele.

        Oba dostają te same ujęcia w towarzystwie innych twarzy z filmu. Z kilku ujęć jednej osoby modele nie umieją
        powiedzieć, kto to jest: raz widzą Pateca wszędzie, raz nigdzie.
        """
        if not big:
            return set()
        shown = {**self.company, **big}

        def picture(second):
            face, frame = shown[second]
            return second, gemini.image(self.closeup(frame, face, frame.with_name(f"zblizenie_{frame.name}")))

        with ThreadPoolExecutor(4) as pool:
            pictures = dict(pool.map(picture, sorted(shown)))
        sure = set()
        seconds = sorted(big)
        for first in range(0, len(seconds), BATCH - COMPANY):
            group = set(seconds[first:first + BATCH - COMPANY])
            asked = sorted(group | set(self.company))
            likely, model = self._ask(asked, pictures)
            if likely & group:
                sure |= likely & group & self._confirm(asked, pictures, model)
        return sure

    def _show(self, seconds, pictures, question, **options):
        parts = [*self.refs, gemini.text("Ujęcia z filmu:")]
        for number, second in enumerate(seconds, 1):
            parts += [gemini.text(f"Ujęcie {number}:"), pictures[second]]
        return self.client.ask([*parts, gemini.text(question)], resolution="MEDIUM", temperature=0.0, timeout=45, **options)

    def _confirm(self, seconds, pictures, first_model):
        """Sekundy, które inny model wkłada do grupy „patec” i do żadnej innej."""
        answer, _ = self._show(seconds, pictures, CONFIRM, skip_models={first_model})
        groups = {name: {n for n in numbers if isinstance(n, int)} for name, numbers in answer.items() if isinstance(numbers, list)} if isinstance(answer, dict) else {}
        others = set().union(*(numbers for name, numbers in groups.items() if name != "patec"))
        return {second for number, second in enumerate(seconds, 1) if number in groups.get("patec", set()) - others}

    def _ask(self, seconds, pictures):
        """(sekundy z Patecem na wierzchu i bez niczego na twarzy, model, który tak odpowiedział)."""
        answer, model = self._show(seconds, pictures, PROMPT)
        yes = set()
        for entry in gemini.as_list(answer):
            try:
                if entry["patec"] is True and entry["zaslonieta"] is False and float(entry["score"]) >= MIN_SCORE and 1 <= entry["nr"] <= len(seconds):
                    yes.add(seconds[int(entry["nr"]) - 1])
            except (KeyError, TypeError, ValueError):
                continue
        return yes, model

    # --- początek w samym momencie -------------------------------------------------------------------------------

    def _from_moments(self, shorts, spans):
        """Początek dobry sam z siebie albo przesunięty. Twarz musi być w klatce startowej i pół sekundy dalej."""
        wanted = []
        for short, (start, end) in zip(shorts, spans):
            candidates = [start]
            if short.get("part") != "PART 2":
                limit = min(start + 8, max(short["latest_start_s"], start), end - MIN_LEN)
                candidates = sorted({start, *_steps(max(0.0, start - 3), start, 1.0), *_steps(start, limit, 0.5)}, key=lambda t: (abs(t - start), t))
            wanted.append([(c, round(c + 0.5, 3)) for c in candidates])
        big = self._big_faces({t for pairs in wanted for pair in pairs for t in pair}) if wanted else {}
        wanted = [[pair for pair in pairs if big.keys() >= set(pair)] for pairs in wanted]
        sure = self._is_patec({t: big[t] for pairs in wanted for pair in pairs for t in pair})

        found = []
        for pairs, (start, end) in zip(wanted, spans):
            chosen = next((pair[0] for pair in pairs if sure >= set(pair)), None)
            found.append(None if chosen is None else
                         {"kind": "natural" if chosen == start else "shifted", "start_s": chosen, "end_s": end, "hook": None})
        return found

    # --- wstawki -------------------------------------------------------------------------------------------------

    def _hooks(self, spans, progress):
        """Dla każdej rolki krótka wstawka z Patecem: najpierw z tej samej sceny, potem z całego filmu. Bez powtórek."""
        scenes = []
        for start, end in spans:
            faces = self._big_faces(_steps(math.ceil(start + 8), end - HOOK_MIN, 1.0))
            scenes.append(_largest(faces, count=3, apart=3))
        pool = _largest(self.everywhere, count=max(30, BATCH - 3 * len(spans)), apart=10)
        progress(0.6)
        sure = self._is_patec({**pool, **{t: face for scene in scenes for t, face in scene.items()}})
        progress(0.8)
        points = {t: {round(t + p, 3) for p in HOOK_POINTS} for t in sure}
        big = self._big_faces(set().union(*points.values()))
        lasting = {t for t, group in points.items() if big.keys() >= group}  # reszta to mignięcia
        choices = [[t for t in (*scene, *pool) if t in lasting] for scene in scenes]

        hooks, used, failed = [None] * len(spans), [], set()
        for _ in range(HOOK_ROUNDS):
            picks = {}
            for i, (start, _) in enumerate(spans):
                if hooks[i] is None:
                    # nie to, co jest już w innej rolce, ani to, co widz zobaczy zaraz potem
                    taken = [*((t, t + HOOK_MAX) for t in (*used, *picks.values())), (start - 2, start + 8)]
                    free = (t for t in choices[i] if t not in failed and all(t + HOOK_MAX <= a or t >= b for a, b in taken))
                    if (second := next(free, None)) is not None:
                        picks[i] = second
            if not picks:
                break
            sure = self._is_patec({p: big[p] for t in picks.values() for p in points[t]})
            for i, second in picks.items():
                if points[second] <= sure:
                    hooks[i] = {"start_s": second, "end_s": self.quiet(self.video, second + HOOK_MIN, second + HOOK_MAX)}
                    used.append(second)
                else:
                    failed.add(second)
        return hooks


def _largest(big, count, apart):
    """Największe twarze oddalone od siebie o co najmniej `apart` sekund, od największej."""
    chosen = {}
    for second in sorted(big, key=lambda t: -big[t][0]["h"]):
        if len(chosen) < count and all(abs(second - other) >= apart for other in chosen):
            chosen[second] = big[second]
    return chosen
