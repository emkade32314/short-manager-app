"""Rozmowa z Gemini: kilka kluczy, kilka modeli i spokojne przechodzenie między nimi, gdy kończy się limit."""
import base64
import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://generativelanguage.googleapis.com/v1beta/models"
URL = API + "/{}:generateContent"
DEFAULT_MODELS = ["gemini-4-helium", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash",
                  "gemini-3-flash-preview", "gemini-3.5-flash-lite"]
# Do porównywania twarzy wystarcza szybki model. Mocniejsze mają na darmowym kluczu 20 zapytań dziennie, więc idą na film.
FACE_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", *DEFAULT_MODELS[:-1]]
TRANSCRIBE_MODELS = ["gemini-transcribe-1", "gemini-3.5-transcribe"]  # osobne modele do spisywania słów, z osobnym limitem
LAST_RESORT = "gemini-3.1-flash-lite"  # słabszy, ale z dużym limitem dziennym
PAUSES = (20, 60)          # przerwy między kolejnymi obejściami wszystkich modeli
AVOID_SLOW = 300           # tyle omijamy model, który jest przeciążony albo nie odpowiada
LONG_QUOTA = 3600          # limit bez podanego czasu to zwykle limit dzienny: wracamy do niego co godzinę
MIME = {".png": "image/png", ".webp": "image/webp"}


class GeminiError(Exception):
    """Gemini odrzuciło zapytanie albo odpowiedziało czymś, czego nie da się odczytać."""


class GeminiKeyError(GeminiError):
    """Brak klucza albo Gemini go nie przyjmuje."""


class GeminiBusy(GeminiError):
    """Limity się skończyły lub serwery są przeciążone. Warto wrócić za `retry_after` sekund."""

    def __init__(self, retry_after):
        self.retry_after = retry_after
        super().__init__("Gemini jest teraz zajęte albo skończył się limit na kluczu.")


def text(content):
    return {"text": content}


def image(path):
    path = Path(path)
    return {"inlineData": {"mimeType": MIME.get(path.suffix.lower(), "image/jpeg"),
                           "data": base64.b64encode(path.read_bytes()).decode()}}


def youtube_clip(url, start, end, fps=1):
    return {"fileData": {"fileUri": url, "mimeType": "video/mp4"},
            "videoMetadata": {"startOffset": f"{int(start)}s", "endOffset": f"{int(end)}s", "fps": fps}}


def parse_json(raw):
    """JSON z odpowiedzi, także w bloku markdown albo z dopiskiem przed lub po nim."""
    start = re.search(r"[\[{]", raw)
    if not start:
        raise ValueError("brak JSON w odpowiedzi")
    return json.JSONDecoder().raw_decode(raw[start.start():])[0]


def as_list(answer):
    """Tablica z odpowiedzi, także gdy model zapakował ją w obiekt."""
    if isinstance(answer, dict):
        answer = next((v for v in answer.values() if isinstance(v, list)), [])
    return answer if isinstance(answer, list) else []


def _http(url, headers, body, timeout):
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.load(error)
        except ValueError:
            return error.code, {}


def available(key, transport=_http):
    """Modele, które ten klucz może zapytać o film. Samo pytanie o listę nie zużywa limitu."""
    try:
        status, answer = transport(f"{API}?pageSize=200", {"x-goog-api-key": key}, None, 20)
    except OSError as error:
        raise GeminiError("Nie ma połączenia z Gemini. Sprawdź internet.") from error
    if status in (400, 401, 403):
        raise GeminiKeyError("Gemini nie przyjmuje tego klucza.")
    if status != 200:
        raise GeminiError("Gemini teraz nie odpowiada. Spróbuj za chwilę.")
    names = [m["name"].split("/")[-1] for m in answer.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
    return [n for n in names if re.fullmatch(r"gemini-[\d.]+-[\w.-]+", n) and not re.search(r"tts|image|audio|live|embedding|robotics|computer|transcribe", n)]


def _retry_delay(answer):
    for detail in answer.get("error", {}).get("details", []):
        match = re.fullmatch(r"([\d.]+)s", detail.get("retryDelay") or "")
        if match:
            return float(match[1])
    return LONG_QUOTA


def _words(answer, seconds):
    """Słowa z czasem z odpowiedzi modelu do spisywania. Nagranie bez mowy daje pustą listę."""
    candidate = (answer.get("candidates") or [{"finishReason": answer.get("promptFeedback") or "pusta"}])[0]
    if candidate.get("finishReason", "STOP") != "STOP":
        raise ValueError(candidate["finishReason"])
    parts = (candidate.get("content") or {}).get("parts") or []
    heard = [(float(w.get("startOffset", "0s")[:-1]), float(w.get("endOffset", "0s")[:-1]), w["word"])
             for part in parts for w in (part.get("audioTranscription") or {}).get("words", [])]
    if parts and not heard:
        raise ValueError("słowa bez czasów")
    return [[start, max(start, min(end, seconds)), word] for start, end, word in sorted(heard) if start < seconds]


class Gemini:
    def __init__(self, keys, models=None, transport=_http, sleep=time.sleep, clock=time.time):
        self.keys, self.models = list(keys), list(models or DEFAULT_MODELS)
        self._transport, self._sleep, self._clock = transport, sleep, clock
        self._resting = {}  # (model, klucz) -> kiedy limit się odnowi
        self._slow = {}     # model -> do kiedy lepiej go omijać

    def ask(self, parts, *, resolution=None, temperature=0.2, timeout=120, skip_models=()):
        """Zwraca (odpowiedź jako dane, nazwa modelu)."""
        config = {"responseMimeType": "application/json", "temperature": temperature}
        if resolution:
            config["mediaResolution"] = f"MEDIA_RESOLUTION_{resolution}"
        models = [m for m in self.models if m not in skip_models] or self.models
        return self._send(parts, config, models, self._read, timeout)

    def transcribe(self, audio, mime, seconds, timeout=180):
        """Słowa z nagrania: [[początek, koniec, słowo], ...]. `seconds` to długość nagrania."""
        sound = {"inlineData": {"mimeType": mime, "data": base64.b64encode(audio).decode()}}
        config = {"audioTranscriptionConfig": {"wordTimestamp": True, "languageCodes": ["pl-PL"]}}
        return self._send([sound], config, self.models, lambda answer: _words(answer, seconds), timeout)[0]

    def _send(self, parts, config, models, read, timeout):
        """Pyta kolejne modele i klucze, aż któryś odpowie czymś, co `read` potrafi odczytać."""
        if not self.keys:
            raise GeminiKeyError("Brak klucza Gemini. Wklej go w Ustawieniach.")
        body = json.dumps({"contents": [{"parts": parts}], "generationConfig": config}).encode()

        for pause in (*PAUSES, None):
            overloaded, refusal, bad_keys = False, None, set()
            now = self._clock()
            for model in sorted(models, key=lambda m: self._slow.get(m, 0) > now):  # przeciążone na końcu
                for key in self.keys:
                    if key in bad_keys or self._resting.get((model, key), 0) > self._clock():
                        continue
                    try:
                        status, answer = self._transport(URL.format(model), {"x-goog-api-key": key, "Content-Type": "application/json"},
                                                         body, timeout)
                    except OSError:
                        overloaded = True
                        self._slow[model] = self._clock() + AVOID_SLOW
                        break
                    message = str(answer.get("error", {}).get("message", ""))
                    if status == 200:
                        try:
                            return read(answer), model
                        except ValueError as error:
                            refusal = f"{model}: nieczytelna odpowiedź ({error})"
                            break
                    if status == 429:
                        self._resting[model, key] = self._clock() + _retry_delay(answer)
                    elif status in (401, 403) or "api key" in message.lower():
                        bad_keys.add(key)
                    elif status >= 500:
                        overloaded = True
                        self._slow[model] = self._clock() + AVOID_SLOW
                        break
                    else:
                        if status != 404:
                            refusal = f"{model}: {message[:300] or status}"
                        break
            if len(bad_keys) == len(self.keys):
                raise GeminiKeyError("Gemini nie przyjmuje klucza. Sprawdź go w Ustawieniach.")
            if not overloaded:
                break
            if pause:
                self._sleep(pause)

        waits = [until - self._clock() for (model, _), until in self._resting.items() if model in models and until > self._clock()]
        if overloaded or waits:
            raise GeminiBusy(min(waits, default=300) if not overloaded else 300)
        raise GeminiError(refusal or "Żaden z wybranych modeli Gemini nie jest dostępny.")

    @staticmethod
    def _read(answer):
        candidates = answer.get("candidates") or [{}]
        texts = [p["text"] for p in (candidates[0].get("content") or {}).get("parts") or [] if p.get("text") and not p.get("thought")]
        if not texts:
            raise ValueError(candidates[0].get("finishReason") or answer.get("promptFeedback") or "pusta")
        return parse_json("".join(texts))


class Clients:
    """Ten sam klient, dopóki nie zmienią się klucze ani modele: pamięta, które limity się skończyły."""

    def __init__(self, settings):
        self._settings, self._known, self._lock = settings, {}, threading.Lock()

    def __call__(self, models):
        keys = self._settings.get("gemini_keys")
        if not keys:
            raise GeminiKeyError("Nie ma klucza Gemini. Wklej go w Ustawieniach.")
        with self._lock:
            return self._known.setdefault((tuple(keys), tuple(models)), Gemini(keys, models))
