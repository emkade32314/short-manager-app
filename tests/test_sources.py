import json
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

import pytest

from shortmanager import sources

TEXT = "Szyb ma głębokość 1300 metrów i jest najgłębszy w kraju. Górnicy mówią na niego „Stary” – od 1974 roku."


@pytest.mark.parametrize("quote, there", [
    ("szyb ma  głębokość 1300 metrów", True),
    ('mówią na niego "Stary" - od 1974 roku', True),
    ("Szyb ma głębokość 1300 metrów i jest najgłębszy w kraju...", True),
    ("Szyb ma głębokość 1500 metrów", False),
    ("300 metrów i jest najgłębszy", False),   # ucięta liczba
    ("łębokość 1300 metrów i jest", False),    # ucięte słowo
    ("1300 metrów", False),                    # za krótki, żeby cokolwiek udowodnić
    ("", False),
])
def test_quote_must_really_be_in_the_text(quote, there):
    assert sources.has_quote(TEXT, quote) is there


def test_thousands_with_a_space_are_one_number():
    assert not sources.has_quote("Zginęło tam 12 300 osób w ciągu roku.", "300 osób w ciągu roku")
    assert sources.has_quote("Zginęło tam 12\u00a0300 osób w ciągu roku.", "12 300 osób w ciągu roku")


@pytest.mark.parametrize("fact, quote, same", [
    ("Szyb ma 1300 metrów.", "głębokość 1300 metrów", True),
    ("Szyb ma 1 300 metrów.", "głębokość 1300 metrów", True),
    ("Temperatura to 48,5 stopnia.", "wynosi 48.5 stopnia", True),
    ("Szyb ma 1500 metrów.", "głębokość 1300 metrów", False),
    ("Zjazd trwa bardzo długo.", "głębokość 1300 metrów", True),
])
def test_numbers_in_the_fact_come_from_the_quote(fact, quote, same):
    assert sources.same_numbers(fact, quote) is same


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(sources, "_sleep", lambda seconds: None)


def wiki(pages, broken=False):
    asked = []

    def fetch(url):
        asked.append(url)
        if broken:
            raise OSError("brak sieci")
        ask = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert ask["generator"] == "search" and ask["gsrlimit"] == "1"
        hit = list(pages)[int(ask["gsroffset"]):][:1]
        answer = {"pages": [{"title": t, "fullurl": f"https://pl.wikipedia.org/wiki/{t}", **pages[t]} for t in hit]} if hit else {}
        return "application/json", json.dumps({"query": answer}).encode(), url
    fetch.asked = asked
    return fetch


def test_wikipedia_skips_pages_without_content():
    fetch = wiki({"Szyb": {"extract": "", "pageprops": {}}, "Rudna kopalnia": {"extract": "Rudna może oznaczać: " * 20, "pageprops": {"disambiguation": ""}},
                  "Kopalnia": {"extract": "Kopalnia działa od lat. " * 40}, "Kopalnia 2": {"extract": "Druga kopalnia. " * 40}, "Kopalnia 3": {"extract": "x" * 999}})
    found = sources.wikipedia("kopalnia & szyb", limit=2, fetch=fetch)
    assert [s.title for s in found] == ["Kopalnia", "Kopalnia 2"]
    assert found[0].url == "https://pl.wikipedia.org/wiki/Kopalnia" and found[0].text.startswith("Kopalnia działa")
    assert "kopalnia+%26+szyb" in fetch.asked[0] and fetch.asked[0].startswith("https://pl.wikipedia.org/")


def test_good_first_article_costs_one_question():
    fetch = wiki({f"Kopalnia {n}": {"extract": "Kopalnia działa od lat. " * 40} for n in range(5)})
    assert [s.title for s in sources.wikipedia("kopalnia", fetch=fetch)] == ["Kopalnia 0"] and len(fetch.asked) == 1


@pytest.mark.parametrize("query, title, fits", [
    ("czarna pizza węgiel aktywny", "Niemcy", False), ("szczeliny lodowcowe", "Szczelina lodowcowa", True), ("pustynia Wadi Rum", "Wadi Rum", True),
    ("polski akcent Jordania", "Angelina Jolie", False), ("K2", "K2", True), ("w pustyni i w puszczy", "W kręgu", False)])
def test_article_must_have_something_to_do_with_the_question(query, title, fits):
    found = sources.wikipedia(query, fetch=wiki({title: {"extract": "Treść artykułu. " * 40}}))
    assert [s.title for s in found] == ([title] if fits else [])


def test_wikipedia_limits_text_and_language():
    fetch = wiki({"Mine": {"extract": "word " * 20000}})
    found = sources.wikipedia("mine", lang="en", fetch=fetch)
    assert len(found[0].text) <= sources.MAX_TEXT and fetch.asked[0].startswith("https://en.")
    sources.wikipedia("mine", lang="evil.com/", fetch=fetch)
    assert fetch.asked[-1].startswith("https://pl.wikipedia.org/")


def http_error(code, retry_after=None):
    return urllib.error.HTTPError("https://pl.wikipedia.org", code, "", {"Retry-After": retry_after} if retry_after else {}, None)


@pytest.mark.parametrize("trouble, wait", [(http_error(429, "7"), 7), (http_error(503), 5), (b'{"error": {"code": "cirrussearch-too-busy-error"}}', 5)],
                         ids=["429", "503", "zajęta wyszukiwarka"])
def test_busy_wikipedia_gets_the_time_it_asks_for(monkeypatch, trouble, wait):
    slept, good = [], wiki({"Kopalnia": {"extract": "Kopalnia działa od lat. " * 40}})
    monkeypatch.setattr(sources, "_sleep", slept.append)
    troubles = [trouble]

    def fetch(url):
        if troubles:
            now = troubles.pop()
            if isinstance(now, Exception):
                raise now
            return "application/json", now, url
        return good(url)
    assert [s.title for s in sources.wikipedia("kopalnia", fetch=fetch)] == ["Kopalnia"]
    assert wait in slept


def test_silent_wikipedia_is_not_an_empty_answer(monkeypatch):
    monkeypatch.setattr(sources, "_sleep", lambda s: None)
    fetch = wiki({}, broken=True)
    with pytest.raises(sources.Unavailable):
        sources.wikipedia("cokolwiek", fetch=fetch)
    assert len(fetch.asked) == sources.TRIES
    assert sources.wikipedia("cokolwiek", fetch=wiki({})) == []


@pytest.mark.parametrize("url", ["ftp://example.com/x", "file:///etc/passwd", "nie link", "http://localhost/x", "http://127.0.0.1:8770/api/settings",
                                 "http://192.168.1.1/", "http://[::1]/", "http://100.72.1.1/", "http://169.254.169.254/latest"])
def test_home_network_is_out_of_reach(url):
    with pytest.raises(sources.BadLink):
        sources.check_public(url)


def test_public_name_with_a_private_address():
    with pytest.raises(sources.BadLink):
        sources.check_public("https://example.com/", resolve=lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443)), (0, 0, 0, "", ("10.0.0.5", 443))])
    sources.check_public("https://example.com/", resolve=lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443))])


def test_redirect_is_checked_too():
    with pytest.raises(sources.BadLink):
        sources.PublicOnly().redirect_request(urllib.request.Request("https://example.com/"), None, 302, "Found", {}, "http://127.0.0.1:8770/api/state")


PAGE = ("<html><head><title>Wyspa &amp; ludzie</title><style>p{}</style></head><body><nav>Menu strony</nav><h1>Wyspa</h1>"
        "<p>Na wyspie mieszka <b>45</b> osób.</p><script>var tajne=1</script><p>" + "Zdanie o wyspie. " * 30 + "</p></body></html>").encode()


def test_article_becomes_a_source():
    found = sources.from_link("https://example.com/wyspa", fetch=lambda url: ("text/html; charset=utf-8", PAGE, "https://example.com/wyspa-2"))
    assert found.title == "Wyspa & ludzie" and found.url == "https://example.com/wyspa-2"
    assert "Na wyspie mieszka 45 osób." in found.text and "tajne" not in found.text and "Menu" not in found.text


@pytest.mark.parametrize("answer", [("text/html", b"<html><body><p>Nic</p></body></html>", "u"), ("application/pdf", b"%PDF", "u")])
def test_page_without_text(answer):
    with pytest.raises(sources.BadLink):
        sources.from_link("https://example.com/x", fetch=lambda url: answer)


def test_unreachable_page():
    def fetch(url):
        raise OSError("timeout")
    with pytest.raises(sources.BadLink):
        sources.from_link("https://example.com/x", fetch=fetch)


def test_film_link_gives_title_and_description():
    seen = []

    def video(url):
        seen.append(url)
        return {"title": "Spałem w jaskini", "description": "Opis filmu", "webpage_url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"}
    found = sources.from_link("https://youtu.be/aaaaaaaaaaa", video=video, fetch=None)
    assert (found.title, found.text, found.url) == ("Spałem w jaskini", "Spałem w jaskini\nOpis filmu", "https://www.youtube.com/watch?v=aaaaaaaaaaa")
    sources.from_link("https://www.tiktok.com/@kto/video/1", video=video, fetch=None)
    assert len(seen) == 2
