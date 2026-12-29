"""Źródła ciekawostek: Wikipedia i wklejony link. Tu też sprawdza się, czy cytat naprawdę jest w tekście."""
import ipaddress
import json
import re
import socket
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit

import yt_dlp

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; desktop-client/1.0)", "Accept-Language": "pl,en;q=0.7"}
FILMS = ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "fb.watch")
MAX_PAGE = 3_000_000
MAX_TEXT = 12_000   # tyle znaków jednego źródła dostaje Gemini
MIN_TEXT = 300      # krótsza strona to zwykle menu albo prośba o zalogowanie
MIN_QUOTE = 15
TRIES = 4
GAP = 0.3           # przerwa przed każdym pytaniem do Wikipedii
_one_at_a_time = threading.Lock()
_sleep = time.sleep


class BadLink(Exception):
    """Z tego linku nic nie weźmiemy. Treść jest dla człowieka."""


class Unavailable(Exception):
    """Wikipedia mimo kilku prób nie odpowiada."""


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    text: str


# --- czy to naprawdę tam stoi ------------------------------------------------------------------------------------

def _plain(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"[„”“«»‟\"'’‘‚`]", '"', text)
    text = re.sub(r"[‐‑‒–—−]", "-", text)
    return " ".join(text.split())


def has_quote(text, quote):
    """Czy cytat jest w tekście słowo w słowo. Ucięta liczba albo ucięte słowo się nie liczy."""
    quote = _plain(quote).strip(' .…"')
    if len(quote) < MIN_QUOTE:
        return False
    before = r"(?<!\w)" + (r"(?<!\d[ .,])" if quote[0].isdigit() else "")
    after = (r"(?![ .,]?\d)" if quote[-1].isdigit() else "") + r"(?!\w)"
    return re.search(before + re.escape(quote) + after, _plain(text)) is not None


def _numbers(text):
    text = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "", _plain(text))
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", text)}


def same_numbers(fact, quote):
    """Czy każda liczba z ciekawostki jest w cytacie."""
    return _numbers(fact) <= _numbers(quote)


# --- pobieranie --------------------------------------------------------------------------------------------------

def check_public(url, resolve=socket.getaddrinfo):
    """Przepuszcza tylko adresy w internecie, żeby link nie zaglądał do sieci domowej ani do tego programu."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BadLink("To nie jest link do strony.")
    try:
        found = {ipaddress.ip_address(entry[4][0]) for entry in resolve(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)}
    except (OSError, ValueError, UnicodeError) as error:
        raise BadLink("Nie ma takiej strony albo nie działa internet.") from error
    if not found or not all(address.is_global for address in found):
        raise BadLink("Ten link prowadzi do sieci domowej, a nie do strony w internecie.")


class PublicOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, answer, code, message, headers, new_url):
        check_public(new_url)
        return super().redirect_request(request, answer, code, message, headers, new_url)


def _fetch(url):
    """(typ treści, treść, adres po przekierowaniach)"""
    check_public(url)
    opener = urllib.request.build_opener(PublicOnly)
    with opener.open(urllib.request.Request(url, headers=HEADERS), timeout=20) as answer:
        return answer.headers.get("Content-Type", ""), answer.read(MAX_PAGE), answer.url


def _retry_after(headers):
    value = str((headers or {}).get("Retry-After") or "")
    return min(int(value), 60) if value.isdigit() else 5


def _ask_wikipedia(url, fetch):
    """Odpowiedź API. Pytania idą pojedynczo i czekają tyle, ile Wikipedia każe."""
    for last in (*[False] * (TRIES - 1), True):
        try:
            with _one_at_a_time:
                _sleep(GAP)
                answer = json.loads(fetch(url)[1])
            if "error" not in answer:
                return answer.get("query", {})
            wait = 5  # np. „wyszukiwarka zajęta”, przysyłana jako zwykła, poprawna odpowiedź
        except urllib.error.HTTPError as error:
            wait = _retry_after(error.headers)
        except (OSError, ValueError, BadLink):
            wait = 2
        if not last:
            _sleep(wait)
    raise Unavailable("Wikipedia teraz nie odpowiada.")


def _related(query, title):
    """Czy tytuł artykułu ma z hasłem wspólne słowo. Początek słowa wystarcza, bo końcówki się odmieniają."""
    stems = [{word[:5] for word in re.findall(r"\w+", text.casefold()) if len(word) > 3 or any(c.isdigit() for c in word)} for text in (query, title)]
    return bool(stems[0] & stems[1]) or query.casefold() == title.casefold()


def wikipedia(query, lang="pl", limit=1, fetch=_fetch):
    """Najlepiej pasujące artykuły, które mają treść. Pusta lista oznacza, że takich nie ma.

    Wynik wyszukiwania przychodzi od razu z treścią, po jednym: Wikipedia pozwala tylko na kilka pytań na minutę.
    """
    site = f"https://{lang if lang in ('pl', 'en') else 'pl'}.wikipedia.org/w/api.php?"
    articles = []
    for place in range(limit + 2):
        ask = {"action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrsearch": query, "gsrlimit": 1, "gsroffset": place,
               "prop": "extracts|info|pageprops", "explaintext": 1, "inprop": "url"}
        page = next(iter(_ask_wikipedia(site + urlencode(ask), fetch).get("pages") or []), None)
        if not page:
            break
        text = page.get("extract") or ""
        if _related(query, page["title"]) and len(text) >= MIN_TEXT and "disambiguation" not in page.get("pageprops", {}):
            articles.append(Source(page["title"], page["fullurl"], text[:MAX_TEXT]))
        if len(articles) == limit:
            break
    return articles


def _video(url):
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True}) as ydl:
        return ydl.extract_info(url, download=False, process=False)


def from_link(url, fetch=_fetch, video=_video):
    """Wklejony link jako źródło: tekst artykułu albo tytuł i opis filmu."""
    host = (urlsplit(url).hostname or "").lower()
    if any(host == name or host.endswith("." + name) for name in FILMS):
        try:
            info = video(url)
        except yt_dlp.utils.YoutubeDLError as error:
            raise BadLink("Tego filmu nie da się odczytać. Sprawdź, czy jest publiczny.") from error
        title = (info.get("title") or "").strip()
        return Source(title, info.get("webpage_url") or url, f"{title}\n{info.get('description') or ''}".strip()[:MAX_TEXT])
    try:
        kind, content, address = fetch(url)
    except OSError as error:
        raise BadLink("Ta strona się nie otwiera.") from error
    page = _Page()
    if "html" in kind:
        charset = re.search(r"charset=([\w-]+)", kind)
        try:
            page.feed(content.decode(charset[1] if charset else "utf-8", "replace"))
        except LookupError:  # strona podaje nieistniejące kodowanie
            page.feed(content.decode("utf-8", "replace"))
    text = "\n".join(line for line in (" ".join(part.split()) for part in "".join(page.text).split("\n")) if line)
    if len(text) < MIN_TEXT:
        raise BadLink("Na tej stronie nie ma tekstu, z którego można skorzystać.")
    return Source(" ".join("".join(page.title).split()) or address, address, text[:MAX_TEXT])


class _Page(HTMLParser):
    """Sam tekst artykułu, bez menu, skryptów i stopki."""
    SKIP = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "template"}
    BLOCKS = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr", "section", "article", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.title, self._skipped, self._in_title = [], [], [], False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skipped.append(tag)
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCKS:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in self._skipped:
            del self._skipped[self._skipped.index(tag):]
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCKS:
            self.text.append("\n")

    def handle_data(self, data):
        if self._in_title and not self._skipped:
            self.title.append(data)
        elif not self._skipped:
            self.text.append(data)
