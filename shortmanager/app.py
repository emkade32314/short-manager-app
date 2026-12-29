"""Wszystko, co ekran może zrobić, bez wiedzy o HTTP."""
import base64
import subprocess
import urllib.parse
from pathlib import Path

from . import VERSION, devices, gemini, guidelines, ideas, network, notify, photos, report, template
from .door import Door
from .pipeline import pieces_length
from .places import Places
from .settings import SPEECH
from .updates import Updates

MODELS = {"model": "shorts_models", "ideas_model": "ideas_models"}
FILM_FIELDS = ("id", "url", "title", "duration", "status", "progress", "message", "retry_at")
SHORT_FIELDS = ("id", "part", "title", "start_s", "status", "progress", "message")
DOWNLOAD_FIELDS = ("id", "url", "platform", "title", "kind", "lines", "status", "progress", "message", "count", "retry_at")
FOLDERS = {"render_folder": "Folder na gotowe rolki", "downloads_folder": "Folder na pobrane pliki", "work_folder": "Folder na filmy i pliki robocze"}
JOB_FIELDS = ("id", "topic", "status", "message", "retry_at")


class Refused(Exception):
    """Prośba, której nie da się spełnić. Treść jest dla człowieka."""

    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def reveal_in_finder(file):
    subprocess.run(["open", "-R", file], check=False)


def choose_folder_window(prompt):
    """Systemowe okno wyboru folderu. None, gdy ktoś je zamknie."""
    script = ("tell me to activate", f'return POSIX path of (choose folder with prompt "{prompt}")')
    done = subprocess.run(["osascript", *(part for line in script for part in ("-e", line))], capture_output=True, text=True)
    return done.stdout.strip().rstrip("/") or None


class App:
    def __init__(self, places, settings, store, pipeline, thinker, downloader, *, reveal=reveal_in_finder, choose_folder=choose_folder_window,
                 models=gemini.available, port=0, make_remote=None, updates=None):
        """`make_remote(app)` robi serwer dla urządzeń z sieci. Bez niego program jest tylko dla tego Maca."""
        self.places, self.settings, self.store, self.port = places, settings, store, port
        self.devices, self.notifier = devices.Devices(store), notify.Notifier(settings, store)
        for worker in (pipeline, thinker, downloader):
            worker.tell = self.notifier.finished
        self.door = Door(lambda: make_remote(self), lambda: bool(make_remote) and bool(self.devices.all() or self.devices.code()), store)
        self.pipeline, self.thinker, self.downloader = pipeline, thinker, downloader
        self.updates = updates or Updates(places, store, None)
        self._reveal, self._choose_folder, self._models = reveal, choose_folder, models

    # --- odczyt --------------------------------------------------------------------------------------------------

    def state(self):
        films = []
        for film in self.store.films():
            shorts = [{**{k: s[k] for k in SHORT_FIELDS}, "length": pieces_length(s), "opening": (s["opening"] or {}).get("kind"),
                       "has_file": bool(s["file"])} for s in self.store.shorts(film["id"])]
            films.append({**{k: film[k] for k in FILM_FIELDS}, "shorts": shorts})
        problems = self._problems(films)
        return {"version": VERSION, "doing": self._doing(problems), "busy": self._working(), "disk": self.places.disk_name, "disk_ready": self.places.work_disk_ready(),
                "problems": problems, "films": films, "update": {k: v for k, v in self.updates.view().items() if k in ("ready", "news")}}

    def _working(self):
        return any(worker.working for worker in (self.pipeline, self.thinker, self.downloader))

    def _doing(self, problems):
        """Jedno zdanie na pasek menu Maca."""
        if self.pipeline.working:
            film = self.store.film(self.pipeline.current) or {}
            return f"Film: {film.get('title') or film.get('url', '')}"
        if self.downloader.working:
            return "Pobieram plik"
        if self.thinker.working:
            return "Wymyślam pomysły"
        if problems:
            return problems[0]["text"]
        waiting = self.store.unfinished()
        return f"Czeka: {waiting}" if waiting else "Nic się nie dzieje"

    def _problems(self, films):
        found = []
        if not self.places.work_disk_ready():
            found.append({"text": f"Podłącz dysk {self.places.disk_name}. Praca ruszy sama.", "settings": False})
        if not self.settings.get("gemini_keys"):
            found.append({"text": "Dodaj klucz Gemini, żeby program mógł oglądać filmy.", "settings": True})
        if not self.settings.get("render_folder"):
            found.append({"text": "Wybierz folder na gotowe rolki.", "settings": True})
        elif waiting := sum(s["status"] == "waiting_folder" for f in films for s in f["shorts"]):
            found.append({"text": f"Folder na rolki jest niedostępny. Czekające rolki: {waiting}. Trafią tam same, gdy wróci.", "settings": True})
        return found

    def view_settings(self):
        view = self.settings.public()
        return {"render_folder": view["render_folder"], "downloads_folder": view["downloads_folder"] or str(self.places.downloads),
                "work_folder": str(self.places.work), "gemini_keys": view["gemini_keys"], "guidelines": self._guidelines(), "faces": photos.names(self.places.faces),
                "notify": [{"place": notify.place(target), "tail": target[-4:]} for target in self.settings.get("notify_targets")],
                **{name: view[name] for name in SPEECH}, **{name: next(iter(view[key]), "") for name, key in MODELS.items()}}

    def _guidelines(self):
        try:
            text = guidelines.read(self.places.guidelines)
        except guidelines.BadGuidelines:
            text = ""
        return {"title": text.split("\n")[0].removeprefix("# "), "points": len(guidelines.checklist(text)),
                "previous": self.places.guidelines_before.exists()}

    def view_template(self):
        try:
            found = template.Template(self.places.template)
        except template.TemplateError:
            return {"title": "", "missing": [], "previous": self.places.template_before.exists()}
        return {"title": found.default_title, "missing": template.missing(found), "previous": self.places.template_before.exists()}

    def face(self, name):
        return self._photo(photos.find, name)

    def _photo(self, action, name):
        try:
            return action(self.places.faces, urllib.parse.unquote(name))
        except photos.BadPhoto as error:
            raise Refused(404, str(error)) from error

    def ideas(self):
        """Same nazwy. Cały pomysł daje dopiero `idea`."""
        return {"jobs": [{k: job[k] for k in JOB_FIELDS} for job in self.store.idea_jobs()], "guidelines": self.places.guidelines.exists(),
                "ideas": [{"id": i["id"], "title": i["title"], "done": bool(i["done"])} for i in self.store.ideas()]}

    def idea(self, idea_id):
        found = self.store.idea(int(idea_id))
        if not found:
            raise Refused(404, "Tego pomysłu już nie ma.")
        return {"id": found["id"], "title": found["title"], "done": bool(found["done"]), "body": found["body"], "text": ideas.as_text(found["body"])}

    def downloads(self):
        return {"downloads": [{**{k: d[k] for k in DOWNLOAD_FIELDS}, "saved": len(d["files"] or [])} for d in self.store.downloads()]}

    def models(self):
        keys = self.settings.get("gemini_keys")
        return {"models": self._models(keys[0]) if keys else []}

    def journal(self):
        return {"entries": self.store.journal()}

    def report(self):
        return report.build(self)

    def view_devices(self):
        return {"devices": self.devices.all(), "code": self.devices.code(), "addresses": network.addresses(self.port)}

    def view_updates(self):
        return self.updates.view()

    # --- zmiany --------------------------------------------------------------------------------------------------

    def update_action(self, action):
        {"check": self.updates.ask, "install": self.updates.install, "seen": self.updates.seen}[action]()
        return self.updates.view()

    def add_films(self, body):
        return self.pipeline.add(text_of(body, "text"))

    def film_action(self, film_id, action):
        getattr(self.pipeline, action)(film_id)
        return {}

    def rename(self, short_id, body):
        try:
            self.pipeline.retitle(int(short_id), text_of(body, "title"))
        except ValueError as error:
            raise Refused(400, str(error)) from error
        return {}

    def reveal(self, short_id):
        return self._show((self.store.short(int(short_id)) or {}).get("file"))

    def _show(self, file):
        self._reveal(str(_existing(file)))
        return {}

    def reel_file(self, short_id):
        return _existing((self.store.short(int(short_id)) or {}).get("file"))

    def downloaded_file(self, download_id, number):
        return _existing(next(iter(self._downloaded(download_id)[int(number):]), None))

    def _downloaded(self, download_id):
        return (self.store.download(int(download_id)) or {}).get("files") or []

    def look_at_link(self, body):
        return self.downloader.look(text_of(body, "text"))

    def add_download(self, body):
        lines = body.get("lines")
        if type(lines) is not int:
            raise Refused(400, "Wybierz jakość z listy.")
        return {"id": self.downloader.add(text_of(body, "url"), text_of(body, "kind"), lines)}

    def download_action(self, download_id, action):
        if action == "reveal":
            return self._show(next(iter(self._downloaded(download_id)), None))
        getattr(self.downloader, action)(int(download_id))
        return {}

    def ask_for_ideas(self, body):
        return {"id": self.thinker.ask(text_of(body, "topic"))}

    def job_action(self, job_id, action):
        getattr(self.thinker, action)(int(job_id))
        return {}

    def idea_action(self, idea_id, action):
        self.idea(idea_id)
        if action == "remove":
            self.store.remove_idea(int(idea_id))
        else:
            self.store.update_idea(int(idea_id), done=int(action == "done"))
        return {}

    def new_guidelines(self, body):
        guidelines.replace(self.places, _file_of(body))
        return self.view_settings()

    def old_guidelines(self):
        guidelines.restore(self.places)
        return self.view_settings()

    def new_template(self, body):
        template.replace(self.places, _file_of(body))
        return self.view_template()

    def old_template(self):
        template.restore(self.places)
        return self.view_template()

    def add_face(self, body):
        photos.add(self.places.faces, _file_of(body))
        return self.view_settings()

    def remove_face(self, name):
        self._photo(photos.remove, name)
        return self.view_settings()

    def change_settings(self, body):
        if len(body) != 1:
            raise Refused(400, "Nieznane ustawienie.")
        name = next(iter(body))
        value = text_of(body, name).strip()
        keys = self.settings.get("gemini_keys")
        if name == "add_gemini_key":
            if not value or value in keys:
                raise Refused(400, "Ten klucz już jest dodany." if value else "Wklej klucz.")
            try:
                self._models(value)
            except gemini.GeminiError as error:
                raise Refused(400, str(error)) from error
            self.settings.update({"gemini_keys": [*keys, value]})
        elif name == "remove_gemini_key":
            self.settings.update({"gemini_keys": [k for k in keys if k[-4:] != value]})
        elif name == "add_notify":
            target, known = notify.address(value), self.settings.get("notify_targets")
            if target in known:
                raise Refused(400, "Ten adres już jest dodany.")
            self.settings.update({"notify_targets": [*known, target]})
        elif name == "remove_notify":
            self.settings.update({"notify_targets": [t for t in self.settings.get("notify_targets") if t[-4:] != value]})
        elif name in SPEECH and value in ("", "1"):
            self.settings.update({name: bool(value)})
        elif name in MODELS:
            self.settings.update({MODELS[name]: [value, *(m for m in gemini.DEFAULT_MODELS if m != value)] if value else []})
        else:
            raise Refused(400, "Nieznane ustawienie.")
        return self._changed()

    def pick_folder(self, body):
        which = text_of(body, "which")
        if which not in FOLDERS:
            raise Refused(400, "Nieznane ustawienie.")
        if which == "work_folder":
            self._nothing_going_on()
        folder = self._choose_folder(FOLDERS[which])
        if not folder:
            return self.view_settings()
        if which == "work_folder":
            self._move_work(Path(folder))
        else:
            self.settings.update({which: folder})
        return self._changed()

    def _nothing_going_on(self):
        if self.store.unfinished():
            raise Refused(409, "Najpierw niech skończy się to, co jest w kolejce. Potem zmienisz ten folder.")

    def _move_work(self, folder):
        """Nowe filmy idą do nowego folderu. Dotychczasowe zostają tam, gdzie są, i dalej działają."""
        try:
            Places(self.places.support, folder).ensure()
        except OSError as error:
            raise Refused(400, "W tym folderze nie da się nic zapisać. Wybierz inny.") from error
        self._nothing_going_on()  # okno wyboru mogło stać otwarte długo
        self.settings.update({"work_folder": str(folder)})
        self.places.work = folder

    def try_notifications(self):
        if not self.settings.get("notify_targets"):
            raise Refused(400, "Najpierw dodaj adres z aplikacji ntfy albo Bark.")
        try:
            self.notifier.test()
        except notify.Rejected as error:
            raise Refused(502, str(error)) from error
        return {}

    def show_code(self):
        """Nowy kod dla telefonu albo komputera. Od tej chwili program słucha też w sieci."""
        self.devices.new_code()
        self.door.sync(again_after=devices.CODE_LASTS + 1)
        if not self.door.is_open:
            self.devices.forget_code()
            raise Refused(409, "Ten Mac nie wpuszcza teraz urządzeń z sieci. Uruchom program jeszcze raz.")
        return self.view_devices()

    def remove_device(self, device_id):
        self.devices.remove(int(device_id))
        self.door.sync()
        return self.view_devices()

    def _changed(self):
        """Po zmianie ustawień to, co czekało, może spróbować od razu."""
        self.store.end_waiting()
        for worker in (self.pipeline, self.thinker, self.downloader):
            worker.wake()
        return self.view_settings()


def _existing(file):
    if not file or not Path(file).exists():
        raise Refused(404, "Tego pliku nie ma już w folderze.")
    return Path(file)


def _file_of(body):
    try:
        return base64.b64decode(text_of(body, "file"), validate=True)
    except ValueError as error:
        raise Refused(400, "Ten plik nie doszedł w całości. Spróbuj jeszcze raz.") from error


def text_of(body, name):
    if not isinstance(body.get(name), str):
        raise Refused(400, "Brakuje treści.")
    return body[name]


GET = {"/api/state": App.state, "/api/updates": App.view_updates, "/api/ideas": App.ideas, "/api/downloads": App.downloads, "/api/settings": App.view_settings, "/api/models": App.models, "/api/journal": App.journal,
       "/api/devices": App.view_devices, "/api/template": App.view_template}
POST = [
    (r"/api/films", lambda app, body: app.add_films(body)),
    (r"/api/films/([\w-]{11})/(retry|remove)", lambda app, body, film, action: app.film_action(film, action)),
    (r"/api/shorts/(\d+)/title", lambda app, body, short: app.rename(short, body)),
    (r"/api/shorts/(\d+)/reveal", lambda app, body, short: app.reveal(short)),
    (r"/api/ideas", lambda app, body: app.ask_for_ideas(body)),
    (r"/api/ideas/(\d+)/(done|undone|remove)", lambda app, body, idea, action: app.idea_action(idea, action)),
    (r"/api/idea-jobs/(\d+)/(retry|cancel)", lambda app, body, job, action: app.job_action(job, action)),
    (r"/api/links", lambda app, body: app.look_at_link(body)),
    (r"/api/downloads", lambda app, body: app.add_download(body)),
    (r"/api/downloads/(\d+)/(retry|remove|reveal)", lambda app, body, download, action: app.download_action(download, action)),
    (r"/api/updates/(check|install|seen)", lambda app, body, action: app.update_action(action)),
    (r"/api/notify/test", lambda app, body: app.try_notifications()),
    (r"/api/devices/code", lambda app, body: app.show_code()),
    (r"/api/devices/(\d+)/remove", lambda app, body, device: app.remove_device(device)),
    (r"/api/guidelines", lambda app, body: app.new_guidelines(body)),
    (r"/api/guidelines/restore", lambda app, body: app.old_guidelines()),
    (r"/api/template", lambda app, body: app.new_template(body)),
    (r"/api/template/restore", lambda app, body: app.old_template()),
    (r"/api/faces", lambda app, body: app.add_face(body)),
    (r"/api/faces/([^/]+)/remove", lambda app, body, name: app.remove_face(name)),
    (r"/api/settings", lambda app, body: app.change_settings(body)),
    (r"/api/settings/choose-folder", lambda app, body: app.pick_folder(body)),
]
FILES = [
    (r"/api/shorts/(\d+)/file", App.reel_file),
    (r"/api/downloads/(\d+)/files/(\d+)", App.downloaded_file),
]
ONLY_ON_THE_MAC = r"/api/settings/choose-folder|/api/(shorts|downloads)/\d+/reveal"
