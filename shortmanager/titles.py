"""Tytuły rolek: cenzura słów ryzykownych, podział na linie w szablonie i bezpieczna nazwa pliku."""
import re

MAX_LINE = 22  # tyle znaków mieści się pewnie w jednej linii szablonu przy pełnej wielkości liter
MAX_ROWS = 2   # tyle linii pełnej wielkości mieści się nad filmem
NBSP = "\u00a0"

# Wzorzec, ile pierwszych liter zostaje, ile kolejnych zasłaniają gwiazdki. Przeniesione ze starego programu.
_PL_TAIL = r'[a-ząćęłńóśźż]*'
_RULES = [
    # Krew / krwawienie
    (rf'\bkr[eo]w\b', 2, 1),
    (rf'\bkrw(?:aw{_PL_TAIL}|i[aąęoy]?)\b', 2, 2),
    (rf'\bblood{_PL_TAIL}\b', 2, 2),
    # Zabójstwo / morderstwo / śmierć / samobójstwo / przemoc
    (rf'\bzab(?:ój|oj)(?:stw{_PL_TAIL}|c{_PL_TAIL})\b', 3, 2),
    (rf'\bzabi(?:ć|c|ł{_PL_TAIL}|l{_PL_TAIL}|j{_PL_TAIL})\b', 3, 1),
    (rf'\bmorder(?:stw|c){_PL_TAIL}\b', 4, 2),
    (rf'\bmord(?:ow|uj){_PL_TAIL}\b', 3, 2),
    (rf'\bzamord{_PL_TAIL}\b', 3, 3),
    (rf'\bsamob(?:ój|oj){_PL_TAIL}\b', 4, 3),
    (rf'\bsamookalecz{_PL_TAIL}\b', 4, 4),
    (rf'\b(?:ś|s)mier(?:ć|c{_PL_TAIL}|teln{_PL_TAIL})\b', 2, 2),
    (rf'\b(?:zmarł|zmarl|zdechł|zdechl|zdycha){_PL_TAIL}\b', 2, 2),
    (rf'\btrup(?:y|a|ów|ow|em|ie)?\b', 2, 1),
    (rf'\bzw(?:ł|l)ok{_PL_TAIL}\b', 2, 2),
    (rf'\b(?:zastrzel|postrzel|rozstrzel){_PL_TAIL}\b', 5, 2),
    (rf'\bstrzelanin{_PL_TAIL}\b', 4, 3),
    (rf'\bstrzel(?:a|b|ec|eć|i){_PL_TAIL}\b', 4, 2),
    (rf'\b(?:pistolet|karabin|amunicj|naboj|nabój){_PL_TAIL}\b', 3, 2),
    (rf'\brewolwer{_PL_TAIL}\b', 3, 3),
    (rf'\bbroń\b', 2, 1),
    (rf'\b(?:nóż|noż(?:a|u|em|e|owi)|maczet{_PL_TAIL}|sztylet{_PL_TAIL})\b', 1, 2),
    (rf'\b(?:granat|bomb[aąęoy]|bombow|zamach){_PL_TAIL}\b', 2, 2),
    (rf'\bterrory{_PL_TAIL}\b', 3, 3),
    (rf'\b(?:zgwałc|gwałt|gwalc|gwalt){_PL_TAIL}\b', 2, 2),
    (rf'\b(?:przemoc|tortur|katowa|pobici|pobił|pobil){_PL_TAIL}\b', 3, 2),
    (rf'\bkill(?:ed|ing|er|s)?\b', 1, 2),
    (rf'\bmurder{_PL_TAIL}\b', 2, 2),
    (rf'\bsuicid{_PL_TAIL}\b', 2, 3),
    (rf'\b(?:death|dead|shooting|shooter|weapon|terroris{_PL_TAIL}|rape|assault)\b', 2, 2),
    (rf'\bguns?\b', 1, 1),
    # Narkotyki / używki / przedawkowanie
    (rf'\bnarkotyk{_PL_TAIL}\b', 3, 3),
    (rf'\b(?:kokain|amfetam|heroin|metamfetam|mefedron|marihuan|haszysz|dopalacz|przedawkow){_PL_TAIL}\b', 3, 3),
    (rf'\b(?:ćpa|cpa|ćpun|cpun){_PL_TAIL}\b', 1, 2),
    (rf'\b(?:alkohol|wódk|wodk|pijaństw){_PL_TAIL}\b', 2, 2),
    (rf'\b(?:cocaine|heroin|marijuana|overdose|drugs?)\b', 2, 2),
    (rf'\bweed\b', 1, 2),
    # 18+
    (rf'\b(?:porn|pedofil|pedo|hitler|nazi){_PL_TAIL}\b', 2, 2),
    (rf'\bsex\b', 1, 1),
    (rf'\bseks{_PL_TAIL}\b', 1, 2),
]
# Przekleństwa. Tylko one są wyciszane w dźwięku.
_PREFIX = r'(?:s|w|z|u|o|do|na|od|po|za|wy|pod|prze|przy|roz)?'
_CURSES = [
    (rf'\b{_PREFIX}(?:pierd[oaz]|jeb(?!el)){_PL_TAIL}\b', 2, 3),
    (rf'\bskurw{_PL_TAIL}\b', 2, 3),
    (rf'\b{_PREFIX}(?:kurw|kurew){_PL_TAIL}\b', 2, 2),
    (rf'\b{_PREFIX}chuj{_PL_TAIL}\b', 2, 1),
    (rf'\b(?:pizd|dupa|dupy|dupę|dupie|dupą|gówn|gown|cip[aąęoyk]){_PL_TAIL}\b', 1, 2),
    (rf'\bsuk[aąęi]\b', 1, 2),
    (rf'\b(?:fuck|shit|bitch|asshole){_PL_TAIL}\b', 2, 2),
]


def _compiled(rules):
    return [(re.compile(pattern, re.IGNORECASE), keep, hide) for pattern, keep, hide in rules]


_CURSES = _compiled(_CURSES)
_COMPILED = _compiled(_RULES) + _CURSES


def _mask(word, keep, hide):
    if len(word) <= 2:
        return word[0] + "*" * (len(word) - 1)
    keep = min(keep, len(word) - 2)
    hide = max(1, min(hide, len(word) - keep - 1))
    return word[:keep] + "*" * hide + word[keep + hide:]


def censor(text):
    for pattern, keep, hide in _COMPILED:
        text = pattern.sub(lambda m, k=keep, h=hide: _mask(m[0], k, h), text)
    return text


def is_curse(word):
    """Czy to przekleństwo. Słowo, które Gemini samo zasłoniło gwiazdkami, też nim jest."""
    return bool(re.search(r"\w\*", word)) or any(pattern.search(word) for pattern, *_ in _CURSES)


def _split(words, count):
    """Dzieli słowa na `count` możliwie równych linii."""
    best = {(len(words), 0): (0, 0, [])}  # (od którego słowa, ile linii zostało) -> (najdłuższa, nierówność, linie)
    for left in range(1, count + 1):
        for start in range(len(words) - 1, -1, -1):
            options = []
            for end in range(start + 1, len(words) + 1):
                if rest := best.get((end, left - 1)):
                    line = " ".join(words[start:end])
                    options.append((max(len(line), rest[0]), rest[1] + len(line) ** 2, [line, *rest[2]]))
            if options:
                best[start, left] = min(options)
    return best[0, count][2]


def fit(title):
    """(tekst dla szablonu, wielkość liter 0..1). Wybiera taki podział na linie, przy którym litery są największe.

    Słowa w linii łączą twarde spacje, więc After Effects łamie tytuł dokładnie tam, gdzie trzeba.
    """
    words = title.split()
    best = None
    for count in range(1, min(3, len(words)) + 1):
        lines = _split(words, count)
        size = min(1, MAX_LINE / max(map(len, lines)), MAX_ROWS / count)
        if not best or size > best[1]:
            best = (" ".join(line.replace(" ", NBSP) for line in lines), size)
    return best


def file_name(title):
    """Nazwa pliku, którą przyjmie każdy dysk, także sieciowy."""
    name = re.sub(r"\*+", "-", title)
    name = re.sub(r'[\\/:?"<>|\x00-\x1f]', " ", name)
    name = " ".join(name.split()).strip(" .")
    while len(name.encode()) > 200:
        name = name[:-1].rstrip()
    return name or "rolka"
