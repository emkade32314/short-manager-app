# Short Manager

Aplikacja na Maca, która z linku do filmu na YouTube robi gotowe pionowe rolki:

1. pobiera film z oryginalnym dźwiękiem, bez dubbingu i napisów,
2. Gemini wybiera momenty, przy których ktoś przestanie przewijać,
3. każda rolka zaczyna się od twarzy wybranej osoby, rozpoznanej na podstawie bazy zdjęć,
4. After Effects wstawia tytuł w prawdziwy szablon MOGRT, a ffmpeg składa obraz 2160×3840,
5. plik MP4 trafia do wskazanego folderu.

Poza tym podsuwa pomysły na reelsy według własnych wytycznych i pobiera filmy albo sam dźwięk z YouTube, TikToka, Instagrama i Facebooka. Czego nie ma w zwykłym MP4 (H.264), na przykład 4K w AV1, to zamienia po pobraniu.

W Ustawieniach można włączyć trzy dodatki do shortów: napisy pod filmem, wycinanie ciszy i wyciszanie przekleństw. Na starcie są wyłączone.

Ten sam program otwiera się też na telefonie i drugim komputerze: w Ustawieniach, Urządzeniach pokazuje się jednorazowy kod, a urządzenie zostaje zapamiętane. Dopóki żadne nie jest podłączone, program słucha tylko na tym Macu. Nie wystawiaj go do internetu, poza domem użyj Tailscale.

## Instalacja

Potrzebne: Mac z Apple Silicon i macOS 13 albo nowszym, After Effects z wtyczkami i czcionką użytymi w szablonie oraz własny klucz Gemini.

1. Pobierz `Short-Manager.zip` z [najnowszego wydania](https://github.com/emkade32314/short-manager-app/releases/latest) i rozpakuj.
2. Przenieś `Short Manager 1` do folderu Aplikacje i otwórz.
3. Aplikacja nie ma płatnego podpisu Apple, więc przy pierwszym otwarciu Mac ją zatrzyma. Wejdź w Ustawienia systemowe, Prywatność i ochrona, i kliknij „Otwórz mimo to”.
4. W Ustawieniach programu dodaj klucz Gemini, szablon MOGRT, zdjęcia twarzy i wybierz foldery.

Po zamknięciu okna program pracuje dalej. Ikona na pasku menu pokazuje, co teraz robi, i pozwala go zakończyć.

## Aktualizacje

Program co 6 godzin sprawdza wydania w tym repozytorium. Nowszą wersję pobiera sam, sprawdza jej sumę kontrolną i podpis, a instaluje dopiero wtedy, gdy nic nie pobiera ani nie renderuje i przez 10 minut nikt go nie używa. Jeśli nowa wersja nie wstanie w ciągu minuty, wraca poprzednia. Lista zmian jest w Ustawieniach i w [CHANGELOG.md](CHANGELOG.md).

## Uruchomienie ze źródeł

Poza tym, co wyżej, potrzebne są [uv](https://docs.astral.sh/uv/) i Node.

```bash
sh build_helper.sh
uv run python -m shortmanager
```

Plik `ffmpeg` musi leżeć w `bin/`. Ekran otwiera się pod adresem `http://127.0.0.1:8770/`.

Testy: `uv run python -m pytest`. Testy z prawdziwym After Effects są osobno w `tests/live/`.

## Budowanie i wydawanie

```bash
.venv/bin/python build_app.py          # aplikacja w build/
.venv/bin/python release.py            # testy, aplikacja, kontrola i paczka
.venv/bin/python release.py --publish  # to samo i publikacja na GitHubie
```

Numer wersji jest w `shortmanager/__init__.py`, a opis zmian w `CHANGELOG.md`. Wydanie się nie uda, gdy w paczce jest klucz, zdjęcie, szablon, film, adres e-mail albo prywatna ścieżka, gdy brakuje opisu zmian albo gdy kod nie jest jeszcze wysłany.

W aplikacji są też cudze programy, każdy na swojej licencji: [Python](https://docs.python.org/3/license.html), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [Node](https://github.com/nodejs/node) i ffmpeg 7.1 na licencji GPL ([źródła](https://ffmpeg.org/releases/ffmpeg-7.1.tar.xz)).

W repozytorium nie ma kluczy, zdjęć, szablonu ani filmów. Program trzyma je w `~/Library/Application Support/`.
