"""Prawdziwe kroki kolejki: YouTube, Gemini, After Effects i ffmpeg."""
import shutil
import socket
from contextlib import contextmanager

from . import faces, gemini, layout, media, moments, render, template, youtube


class Steps:
    def __init__(self, places, settings):
        self.places, self.settings = places, settings
        self._clients = {}

    def _client(self, models):
        """Ten sam klient, dopóki nie zmienią się klucze ani modele: pamięta, które limity się skończyły."""
        keys = self.settings.get("gemini_keys")
        if not keys:
            raise gemini.GeminiKeyError("Nie ma klucza Gemini.")
        known = (tuple(keys), tuple(models))
        if known not in self._clients:
            self._clients[known] = gemini.Gemini(keys, models)
        return self._clients[known]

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

    def missing(self):
        if not self.places.template.exists():
            return ["szablon MOGRT"]
        return template.missing(template.Template(self.places.template))

    def render(self, film, short, out, progress):
        with self._workspace(film) as folder:
            picture = template.render(template.Template(self.places.template), short["title"], folder, self.places.support / "szablon-wzor.json")
            progress(0.2)
            render.compose(film["file"], short["opening"], picture, out, lambda done: progress(0.2 + 0.8 * done))
            render.check(out, film["file"], short["opening"])
            facts = media.probe(film["file"])
            if not faces.opens_with_face(out, layout.layout_for(facts["width"], facts["height"]).reel_crop, folder / "kontrola"):
                raise render.BadReel("Na początku gotowej rolki nie widać twarzy.")
