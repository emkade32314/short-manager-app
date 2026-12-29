"""Pomysły na rolki według wytycznych: najpierw zarysy, potem całe koncepty z ciekawostkami ze sprawdzonych źródeł."""
import re

from . import gemini, sources

COUNT = 5             # tyle pomysłów z jednego kliknięcia
SEARCHES = 2          # tyle haseł do Wikipedii na pomysł
TIMEOUT = 240         # pełna paczka to długa odpowiedź

SKETCH = """Jesteś współtwórcą rolek kanału, którego wytyczne masz wyżej. Wymyśl {count} pomysłów na nowe rolki.

Wymagania:
- Każdy pomysł spełnia wytyczne: format z listy, pierwsza sekunda z napięciem albo stawką, osobna historia z wynikiem na końcu.
- Miejsca, przedmioty, rekordy i przepisy istnieją naprawdę. Gdy nie masz pewności, że coś istnieje, wybierz inny pomysł.
- Da się go nagrać z ekipą kilku osób. Rolka nie może zależeć od przypadku, na który twórca nie ma wpływu.
- Pomysły różnią się od siebie miejscem i sytuacją. Bierz konkret: nazwane miejsce, przedmiot, przepis, rekord, a nie „opuszczony budynek”.
- Nie powtarzaj nazw z listy „Już są”.
- "title" to tytuł rolki według wytycznych.
- "search": 1-{searches} nazwy haseł encyklopedycznych (1-3 słowa, w mianowniku), w których będą sprawdzalne fakty do tego pomysłu. "lang": "pl" albo "en".

Zwróć tablicę JSON:
[{{"title": "", "format": "", "situation": "co się dzieje, 1-2 zdania", "search": [{{"q": "", "lang": "pl"}}]}}]"""

WRITE = """Rozpisz każdy z powyższych pomysłów na gotowy koncept dla montażysty. Trzymaj się wytycznych.

- "nr": numer pomysłu.
- "first_second": "frame" co dokładnie widać, "sentence" pierwsze zdanie, "caption" krótki napis na ekranie.
- "steps": przebieg od 0 do końca, 4-7 kroków z czasami w sekundach; "see" co widać, "say" co słychać, dosłownie.
- "context": co trzeba wiedzieć o miejscu, osobie albo sprawie, 2-4 zdania.
- "facts": 3-5 zaskakujących ciekawostek, gotowych do powiedzenia w rolce. Bierz je WYŁĄCZNIE z podanych źródeł. "text": jedno zdanie po polsku. "source": numer źródła. "quote": fragment źródła skopiowany znak w znak, w jego języku, który to potwierdza i zawiera te same liczby. Gdy źródła nic nie dają, zostaw mniej ciekawostek.
- "to_check": 0-3 rzeczy, które trzeba potwierdzić przed nagraniem, bo koncept je zakłada, a źródła o nich nie mówią: czy miejsce istnieje, czy wolno tam wejść i nagrywać, czy ktoś się zgodzi.
- "ending": jak rolka spełnia obietnicę z pierwszej sekundy.
- "checklist": ocena każdego punktu checklisty: "nr", "ok" i "note" do 10 słów. "ok" to true, false albo null, gdy bez nagranego filmu lub znajomości kanału nie da się tego ocenić. Oceniaj surowo.
- Liczby i fakty w całym koncepcie mają pochodzić ze źródeł. Nie zmyślaj ich.

Zwróć tablicę JSON:
[{"nr": 1, "title": "", "format": "", "length_s": 40, "first_second": {"frame": "", "sentence": "", "caption": ""}, "steps": [{"from_s": 0, "to_s": 2, "see": "", "say": ""}], "context": "", "facts": [{"text": "", "source": 1, "quote": ""}], "to_check": [""], "ending": "", "checklist": [{"nr": 1, "ok": true, "note": ""}]}]"""


class NoIdeas(gemini.GeminiError):
    """Gemini odpowiedziało, ale nie ma z tego ani jednego pełnego pomysłu."""


def sketch(client, guidelines, topic, source, known_titles):
    """Zarysy: nazwa, format, sytuacja i hasła, pod którymi szukać faktów."""
    parts = [f"WYTYCZNE:\n{guidelines}", "Już są:\n" + ("\n".join(f"- {t}" for t in known_titles[-150:]) or "nic")]
    if topic:
        parts.append(f"Temat od twórcy: {topic}")
    if source:
        parts.append(f"Materiał, do którego mają nawiązywać pomysły ({source.title}):\n{source.text}")
    answer, _ = client.ask([gemini.text(p) for p in (*parts, SKETCH.format(count=COUNT, searches=SEARCHES))], temperature=1.0, timeout=TIMEOUT)
    taken, found = {_same(t) for t in known_titles}, []
    for entry in gemini.as_list(answer):
        title = _clean(entry.get("title")) if isinstance(entry, dict) else ""
        if title and _same(title) not in taken:
            taken.add(_same(title))
            found.append({"title": title, "format": _clean(entry.get("format")), "situation": _clean(entry.get("situation")),
                          "search": _searches(entry.get("search"))})
    if not found:
        raise NoIdeas("Gemini nie podało żadnego nowego pomysłu.")
    return found[:COUNT]


def write(client, guidelines, checklist, sketches, found):
    """Pełne pomysły. `found` to źródła dla kolejnych zarysów."""
    parts, numbered = [f"WYTYCZNE:\n{guidelines}"], {}
    if checklist:
        parts.append("CHECKLISTA:\n" + "\n".join(f"{n}. {point}" for n, point in enumerate(checklist, 1)))
    for number, (idea, articles) in enumerate(zip(sketches, found), 1):
        parts.append(f"POMYSŁ {number}: {idea['title']}\nFormat: {idea['format']}\n{idea['situation']}")
        for article in articles:
            numbered[len(numbered) + 1] = article
            parts.append(f"Źródło {len(numbered)} ({article.title}):\n{article.text}")
    answer, _ = client.ask([gemini.text(p) for p in (*parts, WRITE)], temperature=0.7, timeout=TIMEOUT)
    ready = {}
    for entry in gemini.as_list(answer):
        idea = _idea(entry, numbered, checklist) if isinstance(entry, dict) else None
        if idea and entry.get("nr") in range(1, len(sketches) + 1):
            ready.setdefault(entry["nr"], idea)
    if not ready:
        raise NoIdeas("Gemini nie rozpisało żadnego pomysłu do końca.")
    return [ready[number] for number in sorted(ready)]


def as_text(idea):
    """Cały pomysł jako zwykły tekst, do skopiowania."""
    first = idea["first_second"]
    marks = {True: "tak", False: "nie", None: "oceń sam"}
    blocks = [
        [idea["title"], f"Format: {idea['format']}", f"Długość: {idea['length_s']} s"],
        ["PIERWSZA SEKUNDA", f"Kadr: {first['frame']}", f"Zdanie: {first['sentence']}", f"Napis: {first['caption']}"],
        ["PRZEBIEG", *(f"{_clock(s['from_s'])}–{_clock(s['to_s'])}  {' / '.join(filter(None, (s['see'], s['say'])))}" for s in idea["steps"])],
        ["KONTEKST", idea["context"]],
        ["CIEKAWOSTKI", *(f"- {f['text']} " + (f"({f['source_title']}: {f['source_url']})" if f["source_url"] else "(do sprawdzenia)") for f in idea["facts"])],
        ["SPRAWDŹ PRZED NAGRANIEM", *(f"- {c}" for c in idea["to_check"])],
        ["ZAKOŃCZENIE", idea["ending"]],
        ["CHECKLISTA", *(f"- {c['point']} {marks[c['ok']]}" + (f", {c['note']}" if c["note"] else "") for c in idea["checklist"])],
    ]
    return "\n\n".join("\n".join(block) for block in blocks if len(block) > 1 and any(block[1:]))


# --- porządkowanie odpowiedzi ------------------------------------------------------------------------------------

def _clean(value, limit=600):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _same(title):
    return re.sub(r"\W+", " ", title.casefold()).strip()


def _clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _number(value):
    try:
        return max(0, round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None


def _dicts(value):
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def _searches(value):
    found = []
    for entry in value if isinstance(value, list) else []:
        query = _clean(entry.get("q") if isinstance(entry, dict) else entry, 80)
        if query:
            found.append([query, "en" if isinstance(entry, dict) and entry.get("lang") == "en" else "pl"])
    return found[:SEARCHES]


def _idea(entry, numbered, checklist):
    """Pomysł w stałym kształcie albo None, gdy brakuje w nim nazwy, pierwszej sekundy lub przebiegu."""
    first = entry.get("first_second") if isinstance(entry.get("first_second"), dict) else {}
    first = {key: _clean(first.get(key)) for key in ("frame", "sentence", "caption")}
    steps = [{"from_s": _number(s.get("from_s")), "to_s": _number(s.get("to_s")), "see": _clean(s.get("see")), "say": _clean(s.get("say"))}
             for s in _dicts(entry.get("steps"))]
    steps = [s for s in steps if None not in (s["from_s"], s["to_s"]) and s["from_s"] < s["to_s"] and (s["see"] or s["say"])]
    title = _clean(entry.get("title"), 120)
    if not (title and first["frame"] and steps):
        return None
    marks = {c.get("nr"): c for c in _dicts(entry.get("checklist"))}
    return {
        "title": title, "format": _clean(entry.get("format"), 120), "first_second": first, "steps": steps,
        "length_s": _number(entry.get("length_s")) or steps[-1]["to_s"], "context": _clean(entry.get("context"), 1500), "ending": _clean(entry.get("ending")),
        "to_check": [t for t in map(_clean, entry["to_check"] if isinstance(entry.get("to_check"), list) else []) if t],
        "facts": [_fact(f, numbered) for f in _dicts(entry.get("facts")) if _clean(f.get("text"))],
        "checklist": [{"point": point, "ok": marks.get(n, {}).get("ok") if isinstance(marks.get(n, {}).get("ok"), bool) else None,
                       "note": _clean(marks.get(n, {}).get("note"), 160)} for n, point in enumerate(checklist, 1)],
    }


def _fact(entry, numbered):
    """Link dostaje tylko ciekawostka, której cytat naprawdę jest w źródle i ma te same liczby."""
    text, quote = _clean(entry.get("text")), _clean(entry.get("quote"))
    source = numbered.get(entry.get("source")) if isinstance(entry.get("source"), int) else None
    if source and sources.has_quote(source.text, quote) and sources.same_numbers(text, quote):
        return {"text": text, "quote": quote, "source_title": source.title, "source_url": source.url}
    return {"text": text, "quote": "", "source_title": "", "source_url": ""}
