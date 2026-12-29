# Short Manager

Aplikacja na Maca, która z linku do filmu na YouTube robi gotowe pionowe rolki:

1. pobiera film z oryginalnym dźwiękiem, bez dubbingu i napisów,
2. Gemini wybiera momenty, przy których ktoś przestanie przewijać,
3. każda rolka zaczyna się od twarzy wybranej osoby, rozpoznanej na podstawie bazy zdjęć,
4. After Effects wstawia tytuł w prawdziwy szablon MOGRT, a ffmpeg składa obraz 2160×3840,
5. plik MP4 trafia do wskazanego folderu.

Wersja 1.0.0 jest w budowie. Gotowe są shorty. Dojdą pomysły na reelsy, pobieranie z TikToka, Instagrama i Facebooka, obsługa z innych urządzeń oraz aplikacja z automatycznymi aktualizacjami. Gotowe wydania pojawią się w zakładce Releases.

## Uruchomienie ze źródeł

Potrzebne: macOS z Apple Silicon, [uv](https://docs.astral.sh/uv/), Node, After Effects z wtyczkami i czcionką użytymi w szablonie oraz własny klucz Gemini.

```bash
sh build_helper.sh
uv run python -m shortmanager
```

Plik `ffmpeg` musi leżeć w `bin/`. Ekran otwiera się pod adresem `http://127.0.0.1:8770/` i jest dostępny tylko z tego Maca.

Testy: `uv run python -m pytest`. Testy z prawdziwym After Effects są osobno w `tests/live/`.

W repozytorium nie ma kluczy, zdjęć, szablonu ani filmów. Program trzyma je w `~/Library/Application Support/`.
