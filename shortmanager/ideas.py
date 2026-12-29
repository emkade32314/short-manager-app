"""Pomysły na rolki według wytycznych: zarysy, całe koncepty z ciekawostkami ze sprawdzonych źródeł i ocena innym modelem."""
import re

from . import gemini, sources

COUNT = 6             # tyle zarysów z jednego kliknięcia, część odpada przy ocenie
SEARCHES = 2          # tyle haseł do Wikipedii na pomysł
TIMEOUT = 240         # pełna paczka to długa odpowiedź
LONG_WAIT = 900       # dłużej nie czekamy na inny model do oceny, bo pomysły są już gotowe

SKETCH = """Jesteś współtwórcą rolek kanału, którego wytyczne masz wyżej. Wymyśl {count} pomysłów na nowe rolki.

Wymagania:
- Każdy pomysł spełnia wytyczne: format z listy, pierwsza sekunda z napięciem albo stawką, osobna historia z wynikiem na końcu.
- Miejsca, przedmioty, rekordy i przepisy istnieją naprawdę. Gdy nie masz pewności, że coś istnieje, wybierz inny pomysł.
- Da się go nagrać z ekipą kilku osób, legalnie i bez narażania życia: wysokość, woda i zamknięte miejsca tylko z zabezpieczeniem. Rolka nie może zależeć od przypadku, na który twórca nie ma wpływu.
- Pomysły różnią się od siebie miejscem i sytuacją. Bierz konkret: nazwane miejsce, przedmiot, przepis, rekord, a nie „opuszczony budynek”.
- Nie powtarzaj nazw z listy „Już są”.
- Rolki, tytuły i hooki przytoczone w wytycznych są już na kanale. Pokazują styl i nie są nowymi pomysłami: nie bierz z nich osób, miejsc ani pytań.
- "title" to tytuł rolki według wytycznych.
- "search": 1-{searches} nazwy haseł encyklopedycznych (1-3 słowa, w mianowniku), w których będą sprawdzalne fakty do tego pomysłu. "lang": "pl" albo "en".

Zwróć tablicę JSON:
[{{"title": "", "format": "", "situation": "co się dzieje, 1-2 zdania", "search": [{{"q": "", "lang": "pl"}}]}}]"""

WRITE = """Rozpisz każdy z powyższych pomysłów na gotowy koncept dla montażysty. Trzymaj się wytycznych.

- "nr": numer pomysłu.
- "first_second": "frame" co dokładnie widać, "sentence" pierwsze zdanie, "caption" krótki napis na ekranie.
- "steps": przebieg od 0 do końca, 4-7 kroków z czasami w sekundach; "see" co widać, "say" co słychać, dosłownie.
- "context": co trzeba wiedzieć o miejscu, osobie albo sprawie, 2-4 zdania.
- "facts": 2-5 ciekawostek, przy których widz pomyśli „nie wiedziałem”. Nie są nimi: powierzchnia, liczba mieszkańców, data założenia, wpis na listę UNESCO. Bierz je WYŁĄCZNIE ze źródeł, których numery stoją pod danym pomysłem. "text": jedno zdanie po polsku. "source": numer źródła. "quote": fragment źródła skopiowany znak w znak, w jego języku, który to potwierdza i zawiera te same liczby. Gdy źródła nie pasują do pomysłu, zostaw pustą listę.
- "ending": jak rolka spełnia obietnicę z pierwszej sekundy.
- Liczby i fakty w całym koncepcie mają pochodzić ze źródeł. Nie zmyślaj ich i nie wciskaj ciekawostek w dialog, gdy zatrzymują akcję.
- Akcja musi być wykonalna, a tytuł, pierwsza sekunda i zakończenie mówić o tym samym.

Zwróć tablicę JSON:
[{"nr": 1, "title": "", "format": "", "length_s": 40, "first_second": {"frame": "", "sentence": "", "caption": ""}, "steps": [{"from_s": 0, "to_s": 2, "see": "", "say": ""}], "context": "", "facts": [{"text": "", "source": 1, "quote": ""}], "ending": ""}]"""

REVIEW = """Jesteś surowym redaktorem kanału. Powyższe koncepty napisał ktoś inny, a twoim zadaniem jest znaleźć, co w nich nie działa. Pochwały są bezużyteczne.

Dla każdego konceptu:
- "reject": jedno zdanie, dlaczego odpada, gdy jest niewykonalny (policz czas, odległość i wysokość), wymaga złamania prawa albo narażenia życia, sprzeczny sam ze sobą oparty na miejscu lub rzeczy, która nie istnieje, nie na zamówiony temat albo jest powtórką rolki przytoczonej w wytycznych. W innym razie "".
- "checklist": wszystkie punkty checklisty. "ok": true tylko wtedy, gdy wskażesz w koncepcie słowa, które punkt spełniają. false, gdy nie spełnia. null, gdy z samego tekstu nie da się tego ocenić, na przykład wyglądu napisu po montażu albo tego, co już było na kanale. "note", do 12 słów: przy true co go spełnia, przy false co konkretnie zmienić, przy null na co ma spojrzeć montażysta.
- "to_check": 0-3 rzeczy do potwierdzenia przed nagraniem, które koncept zakłada bez dowodu, na przykład czy wolno tam wejść z kamerą.

Zwróć tablicę JSON:
[{"nr": 1, "reject": "", "checklist": [{"nr": 1, "ok": true, "note": ""}], "to_check": [""]}]"""


class NoIdeas(gemini.GeminiError):
    """Gemini odpowiedziało, ale nie ma z tego ani jednego pełnego pomysłu."""


class AllRejected(NoIdeas):
    """Ocena odrzuciła wszystko, więc trzeba wymyślić od nowa."""


def _ordered(topic, source):
    """Zamówienie twórcy. Stoi na końcu polecenia, bo wcześniej model je pomijał."""
    about = [f"tematu: {topic}" if topic else "", f"tego, o czym jest materiał „{source.title}”" if source else ""]
    if not any(about):
        return []
    return [f"Zamówienie twórcy: WSZYSTKIE pomysły dotyczą {' i '.join(filter(None, about))}. Pomysł o czymś innym jest błędem, nawet gdy pasuje "
            "do formatu z wytycznych. Nie musisz użyć każdego formatu."]


def sketch(client, guidelines, topic, source, known_titles):
    """Zarysy: nazwa, format, sytuacja i hasła, pod którymi szukać faktów."""
    parts = [f"WYTYCZNE:\n{guidelines}", "Już są:\n" + ("\n".join(f"- {t}" for t in known_titles[-150:]) or "nic")]
    if source:
        parts.append(f"Materiał od twórcy ({source.title}):\n{source.text}")
    parts += [SKETCH.format(count=COUNT, searches=SEARCHES), *_ordered(topic, source)]
    answer, _ = client.ask([gemini.text(p) for p in parts], temperature=1.0, timeout=TIMEOUT)
    taken, found, examples = {_same(t) for t in known_titles}, [], f" {_same(guidelines)} "
    for entry in gemini.as_list(answer):
        title = _clean(entry.get("title")) if isinstance(entry, dict) else ""
        if " " in _same(title) and f" {_same(title)} " in examples:
            continue  # tytuł przepisany z wytycznych
        if title and _same(title) not in taken:
            taken.add(_same(title))
            found.append({"title": title, "format": _clean(entry.get("format")), "situation": _clean(entry.get("situation")),
                          "search": _searches(entry.get("search"))})
    if not found:
        raise NoIdeas("Gemini nie podało żadnego nowego pomysłu.")
    return found[:COUNT]


def write(client, guidelines, sketches, found, material=None):
    """(pełne pomysły, model, który je napisał). `found` to źródła kolejnych zarysów, `material` to źródło dla wszystkich."""
    common = [material] if material else []
    every = list(dict.fromkeys(common + [article for articles in found for article in articles]))
    numbered = dict(enumerate(every, 1))
    parts = [f"WYTYCZNE:\n{guidelines}", *(f"Źródło {n} ({article.title}):\n{article.text}" for n, article in numbered.items())]
    allowed = {}
    for number, (idea, articles) in enumerate(zip(sketches, found), 1):
        allowed[number] = sorted({every.index(article) + 1 for article in common + articles})
        parts.append(f"POMYSŁ {number}: {idea['title']}\nFormat: {idea['format']}\n{idea['situation']}\n"
                     f"Źródła do tego pomysłu: {', '.join(map(str, allowed[number])) or 'brak'}")
    answer, model = client.ask([gemini.text(p) for p in (*parts, WRITE)], temperature=0.7, timeout=TIMEOUT)
    ready = {}
    for number, entry in _by_number(gemini.as_list(answer), len(sketches)).items():
        if idea := _idea(entry, {n: numbered[n] for n in allowed[number]}):
            ready[number] = idea
    if not ready:
        raise NoIdeas("Gemini nie rozpisało żadnego pomysłu do końca.")
    return [ready[number] for number in sorted(ready)], model


def review(client, guidelines, checklist, written, writer, topic="", material=None):
    """Ocena według checklisty. Robi ją inny model niż ten, który pisał, bo sam sobie zaliczał wszystko."""
    parts = [f"WYTYCZNE:\n{guidelines}", "CHECKLISTA:\n" + ("\n".join(f"{n}. {point}" for n, point in enumerate(checklist, 1)) or "brak")]
    parts += [f"KONCEPT {number}:\n{as_text(idea)}" for number, idea in enumerate(written, 1)]
    question = [gemini.text(p) for p in (*parts, REVIEW, *_ordered(topic, material))]
    try:
        answer, _ = client.ask(question, temperature=0.2, timeout=TIMEOUT, skip_models={writer})
    except gemini.GeminiBusy as error:
        if error.retry_after <= LONG_WAIT:
            raise
        answer, _ = client.ask(question, temperature=0.2, timeout=TIMEOUT)
    marks, kept = _by_number(gemini.as_list(answer), len(written)), []
    for number, idea in enumerate(written, 1):
        mark = marks.get(number, {})
        if _clean(mark.get("reject")):
            continue
        points = _by_number(mark.get("checklist"), len(checklist))
        kept.append({**idea, "to_check": [t for t in map(_clean, mark["to_check"] if isinstance(mark.get("to_check"), list) else []) if t],
                     "checklist": [{"point": point, "ok": points[n]["ok"] if isinstance(points.get(n, {}).get("ok"), bool) else None,
                                    "note": _clean(points.get(n, {}).get("note"), 160)} for n, point in enumerate(checklist, 1)]})
    if not kept:
        raise AllRejected("Żaden pomysł nie przeszedł kontroli.")
    return kept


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


def _by_number(entries, count):
    """{numer: wpis}. Wpisy bez numeru, ze złym numerem i powtórzone odpadają."""
    found = {}
    for entry in _dicts(entries):
        if type(entry.get("nr")) is int and 1 <= entry["nr"] <= count:
            found.setdefault(entry["nr"], entry)
    return found


def _searches(value):
    found = []
    for entry in value if isinstance(value, list) else []:
        query = _clean(entry.get("q") if isinstance(entry, dict) else entry, 80)
        if query:
            found.append([query, "en" if isinstance(entry, dict) and entry.get("lang") == "en" else "pl"])
    return found[:SEARCHES]


def _idea(entry, numbered):
    """Pomysł w stałym kształcie albo None, gdy brakuje w nim nazwy, pierwszej sekundy lub przebiegu."""
    first = entry.get("first_second") if isinstance(entry.get("first_second"), dict) else {}
    first = {key: _clean(first.get(key)) for key in ("frame", "sentence", "caption")}
    steps = [{"from_s": _number(s.get("from_s")), "to_s": _number(s.get("to_s")), "see": _clean(s.get("see")), "say": _clean(s.get("say"))}
             for s in _dicts(entry.get("steps"))]
    steps = [s for s in steps if None not in (s["from_s"], s["to_s"]) and s["from_s"] < s["to_s"] and (s["see"] or s["say"])]
    title = _clean(entry.get("title"), 120)
    if not (title and first["frame"] and steps):
        return None
    return {
        "title": title, "format": _clean(entry.get("format"), 120), "first_second": first, "steps": steps,
        "length_s": _number(entry.get("length_s")) or steps[-1]["to_s"], "context": _clean(entry.get("context"), 1500), "ending": _clean(entry.get("ending")),
        "facts": [_fact(f, numbered) for f in _dicts(entry.get("facts")) if _clean(f.get("text"))], "to_check": [], "checklist": [],
    }


def _fact(entry, numbered):
    """Link dostaje tylko ciekawostka, której cytat naprawdę jest w źródle i ma te same liczby."""
    text, quote = _clean(entry.get("text")), _clean(entry.get("quote"))
    source = numbered.get(entry.get("source")) if isinstance(entry.get("source"), int) else None
    if source and sources.has_quote(source.text, quote) and sources.same_numbers(text, quote):
        return {"text": text, "quote": quote, "source_title": source.title, "source_url": source.url}
    return {"text": text, "quote": "", "source_title": "", "source_url": ""}
