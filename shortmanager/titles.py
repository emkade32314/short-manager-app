"""Tytuły rolek: cenzura słów ryzykownych, podział na linie w szablonie i bezpieczna nazwa pliku."""
import re

MAX_LINE = 22  # tyle znaków mieści się pewnie w jednej linii szablonu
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
    # Wulgaryzmy / 18+
    (rf'\b(?:skurw|pierdol|pierdal|spierd|wypierd|napierd|zapierd|pojeb|zjeb){_PL_TAIL}\b', 2, 3),
    (rf'\b(?:kurw|kurew|jeba|jebn){_PL_TAIL}\b', 2, 2),
    (rf'\bchuj{_PL_TAIL}\b', 2, 1),
    (rf'\b(?:pizd|dupa|dupy|dupę|dupie|dupą|gówn|gown|cip[aąęoyk]){_PL_TAIL}\b', 1, 2),
    (rf'\bsuk[aąęi]\b', 1, 2),
    (rf'\b(?:fuck|shit|bitch|asshole|porn|pedofil|pedo|hitler|nazi){_PL_TAIL}\b', 2, 2),
    (rf'\bfuck\b', 1, 2),
    (rf'\bsex\b', 1, 1),
    (rf'\bseks{_PL_TAIL}\b', 1, 2),
]
_COMPILED = [(re.compile(pattern, re.IGNORECASE), keep, hide) for pattern, keep, hide in _RULES]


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


def balance(text, max_line=MAX_LINE):
    """Łączy słowa twardymi spacjami tak, żeby After Effects łamał tytuł na równe linie, a nie zostawiał sieroty."""
    words = text.split()
    best = {len(words): (0, 0, [])}  # od którego słowa -> (liczba linii, kwadraty wolnego miejsca, linie)
    for start in range(len(words) - 1, -1, -1):
        options = []
        for end in range(start + 1, len(words) + 1):
            line = " ".join(words[start:end])
            if len(line) > max_line and end > start + 1:
                break
            count, slack, rest = best[end]
            options.append((count + 1, slack + (max_line - len(line)) ** 2, [line, *rest]))
        best[start] = min(options)
    return " ".join(line.replace(" ", NBSP) for line in best[0][2])


def file_name(title):
    """Nazwa pliku, którą przyjmie każdy dysk, także sieciowy."""
    name = re.sub(r"\*+", "-", title)
    name = re.sub(r'[\\/:?"<>|\x00-\x1f]', " ", name)
    name = " ".join(name.split()).strip(" .")
    while len(name.encode()) > 200:
        name = name[:-1].rstrip()
    return name or "rolka"
