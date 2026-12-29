"""Wybór momentów z filmu, które mają szansę na viral."""
from . import gemini, titles

WINDOW, OVERLAP = 600, 60      # film oglądany po 10 minut, z minutą zakładki
MIN_LEN, MAX_LEN = 25, 60      # długość jednej rolki w sekundach
MAX_PAIR = 110                 # najdłuższa scena dzielona na PART 1 i PART 2
MIN_SCORE = 6
MAX_TITLE = 60

PROMPT = """Jesteś montażystą, który robi viralowe rolki z polskich vlogów podróżniczych i wyzwań (kanał PatecWariatec, widzowie 13-26 lat).
Oglądasz fragment filmu od {start} do {end} sekundy. Patrz na obraz i słuchaj dźwięku.

Wybierz od 0 do 5 momentów, przy których ktoś przestanie przewijać. Lepiej oddać jeden mocny niż pięć średnich.
Mocny moment ma stawkę, napięcie, zaskoczenie, konflikt, śmiech albo szok i jest zrozumiały bez reszty filmu.
Odpadają: widoki bez akcji, reklamy i podziękowania dla sponsora, zapowiedzi, przejazdy, suche wyjaśnienia, prośby o subskrypcję.

Dla każdego momentu podaj:
- "start_s": sekunda, w której zaczyna się pierwsze mocne zdanie lub akcja. Bez wstępu i bez ucinania słowa.
- "end_s": sekunda po puencie. Historia ma się domknąć. Całość trwa od {min_len} do {max_len} sekund.
- "latest_start_s": najpóźniejsza sekunda, od której można zacząć, a historia nadal będzie zrozumiała. Gdy nie da się nic uciąć, powtórz start_s.
- "split_s": zwykle null. Podaj tylko, gdy to jedna ciągła scena trwająca od 60 do {max_pair} sekund, którą warto podzielić na dwie rolki. To sekunda największego napięcia: część pierwsza ma się urwać tuż przed rozwiązaniem. Każda część musi mieć co najmniej {min_len} sekund.
- "title": 3-6 słów po polsku, WIELKIMI LITERAMI. Ma budzić ciekawość i pasować do tego, co naprawdę widać. Bez nazw typu "ROZMOWA NA LOTNISKU". Wzór: "ZABRALI NAM PASZPORTY???", "TEN BŁĄD MÓGŁ NAS ZABIĆ!".
- "first_words": dokładnie pierwsze słowa, które padają po start_s, albo opis dźwięku, gdy nikt nie mówi.
- "why": jedno zdanie, dlaczego to zatrzyma widza.
- "score": 1-10. 9-10 tylko dla momentów, które ktoś wyśle znajomemu.

Czasy podawaj w sekundach całego filmu, czyli między {start} a {end}.
Zwróć wyłącznie tablicę JSON. Gdy nic się nie nadaje, zwróć []."""


def windows(duration):
    found, start = [], 0
    while True:
        end = start + WINDOW
        if end + OVERLAP >= duration:  # resztka jest doklejana do ostatniego okna
            return [*found, (start, int(duration))]
        found.append((start, end))
        start = end - OVERLAP


def _seconds(value):
    if isinstance(value, str) and ":" in value:
        total = 0.0
        for part in value.split(":"):
            total = total * 60 + float(part)
        return total
    return float(value)


def _short_title(raw):
    title = " ".join(str(raw).upper().split())
    if len(title) > MAX_TITLE:
        title = title[:MAX_TITLE + 1].rsplit(" ", 1)[0][:MAX_TITLE]
    return titles.censor(title)


def clean(raw, duration, window):
    """Zostawia tylko momenty z sensownymi czasami. Niczego nie zgaduje: zły czas oznacza odrzucenie."""
    good = []
    for item in raw:
        try:
            start, end, score = _seconds(item["start_s"]), _seconds(item["end_s"]), float(item["score"])
            title = _short_title(item["title"])
        except (KeyError, TypeError, ValueError):
            continue
        end = min(end, duration)
        inside = window[0] <= start < window[1] and end <= window[1] + MAX_LEN
        if not (inside and title and score >= MIN_SCORE and end - start >= MIN_LEN):
            continue
        try:
            split = _seconds(item.get("split_s"))
        except (TypeError, ValueError):
            split = None
        if split is not None:
            parts = (split - start, min(end, start + MAX_PAIR) - split)
            if end - start < MAX_LEN or not all(MIN_LEN <= part <= MAX_LEN for part in parts):
                split = None
        end = min(end, start + (MAX_PAIR if split is not None else MAX_LEN))
        try:
            latest = _seconds(item.get("latest_start_s"))
        except (TypeError, ValueError):
            latest = start
        latest = max(start, min(latest, (split or end) - MIN_LEN))
        good.append({"start_s": start, "end_s": end, "latest_start_s": latest, "split_s": split, "title": title,
                     "first_words": str(item.get("first_words") or ""), "why": str(item.get("why") or ""), "score": score})
    return good


def choose(found, duration):
    """Najlepsze momenty bez powtórek. Dłuższy film daje ich więcej."""
    limit = min(14, max(3, round(duration / 300)))
    kept = []
    for moment in sorted(found, key=lambda m: -m["score"]):
        def overlap(other):
            shared = min(moment["end_s"], other["end_s"]) - max(moment["start_s"], other["start_s"])
            return shared / min(moment["end_s"] - moment["start_s"], other["end_s"] - other["start_s"])
        if len(kept) < limit and all(overlap(other) <= 0.3 for other in kept):
            kept.append(moment)
    return kept


def to_shorts(moment):
    """Jedna rolka albo para PART 1 i PART 2 z tej samej, ciągłej sceny."""
    base = {k: moment[k] for k in ("first_words", "why", "score")}
    start, end, split = moment["start_s"], moment["end_s"], moment["split_s"]
    if split is None:
        return [{**base, "part": None, "title": moment["title"], "start_s": start, "end_s": end, "latest_start_s": moment["latest_start_s"]}]
    return [
        {**base, "part": "PART 1", "title": f"{moment['title']} PART 1", "start_s": start, "end_s": split,
         "latest_start_s": moment["latest_start_s"]},
        {**base, "part": "PART 2", "title": f"{moment['title']} PART 2", "start_s": split, "end_s": end, "latest_start_s": split},
    ]


def find(client, url, duration, progress=lambda done: None, known=None, save=lambda answer: None):
    """Najlepsze momenty z całego filmu. Okna obejrzane wcześniej są w `known`, a każde nowe od razu idzie do `save`."""
    known, found, parts = dict(known or {}), [], windows(duration)
    for number, window in enumerate(parts, 1):
        name = f"{window[0]}-{window[1]}"
        if name not in known:
            prompt = PROMPT.format(start=window[0], end=window[1], min_len=MIN_LEN, max_len=MAX_LEN, max_pair=MAX_PAIR)
            answer, _ = client.ask([gemini.youtube_clip(url, *window), gemini.text(prompt)], resolution="LOW", temperature=0.35, timeout=240)
            known[name] = clean(gemini.as_list(answer), duration, window)
            save({name: known[name]})
        found += known[name]
        progress(number / len(parts))
    return choose(found, duration)
