"""Prawdziwe kroki kolejki: YouTube, Gemini, After Effects i ffmpeg."""
import shutil
import socket
from contextlib import contextmanager

from . import cut, faces, gemini, layout, media, moments, render, speech, template, youtube


class Steps:
    def __init__(self, places, settings, client=None):
        self.places, self.settings = places, settings
        self._client = client or gemini.Clients(settings)

    @contextmanager
    def _workspace(self, film):
        folder = self.places.tmp / film["id"]
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def online(self):
        try:
            socket.create_connection(("www.youtube.com", 443), timeout=5).close()
            return True
        except OSError:
            return False

    def download(self, film, progress, tell):
        return youtube.download(film["url"], self.places.films, progress, tell)

    def moments(self, film, progress, known, save):
        client = self._client(self.settings.get("shorts_models") or gemini.DEFAULT_MODELS)
        return moments.find(client, film["url"], film["duration"], progress, known, save)

    def openings(self, film, shorts, progress):
        facts = media.probe(film["file"])
        look = layout.layout_for(facts["width"], facts["height"])
        with self._workspace(film) as folder:
            finder = faces.Openings(self._client(gemini.FACE_MODELS), self.places.faces, film["file"], facts["duration"], folder,
                                    visible=look.source_crop)
            return finder.find_all(shorts, progress)

    def words(self, film, shorts):
        """Dla każdej rolki słowa każdego jej kawałka. Jedno zapytanie na cały film."""
        parts = [cut.pieces(short["opening"]) for short in shorts]
        with self._workspace(film) as folder:
            heard = iter(speech.listen(self._client(gemini.TRANSCRIBE_MODELS), film["file"], [span for spans in parts for span in spans], folder))
        return [[next(heard) for _ in spans] for spans in parts]

    def _cut(self, film, short, fps):
        """Rozkład rolki według przełączników z Ustawień."""
        opening, words = short["opening"], short["speech"]
        if words is None:
            return cut.plan(opening)
        start, length = cut.pieces(opening)[-1]
        quiet = cut.pauses(media.levels(film["file"], start, length), start) if self.settings.get("cut_silence") else ()
        return cut.plan(opening, words, quiet, fps, captions=self.settings.get("captions"), curses=self.settings.get("mute_curses"))

    def missing(self):
        if not self.places.template.exists():
            return ["szablon MOGRT"]
        return template.missing(template.Template(self.places.template))

    def render(self, film, short, out, progress):
        """Gotowy, sprawdzony plik. Zwraca jego długość w sekundach."""
        facts = media.probe(film["file"])
        what = self._cut(film, short, facts["fps"])
        with self._workspace(film) as folder:
            picture = template.render(template.Template(self.places.template), short["title"], folder, self.places.support / "szablon-wzor.json")
            progress(0.2)
            render.compose(film["file"], what, picture, out, lambda done: progress(0.2 + 0.8 * done))
            render.check(out, film["file"], what)
            if not faces.opens_with_face(out, layout.layout_for(facts["width"], facts["height"]).reel_crop, folder / "kontrola"):
                raise render.BadReel("Na początku gotowej rolki nie widać twarzy.")
        return what.length
