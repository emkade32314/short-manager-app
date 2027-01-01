import base64
import http.client
import json
import random
import threading

import pytest

from shortmanager import VERSION, gemini, links, photos, template, youtube
from shortmanager import places as places_module
from shortmanager.downloader import Downloader
from shortmanager.pipeline import Pipeline
from shortmanager.app import App
from shortmanager.server import make_server
from shortmanager.settings import Settings
from shortmanager.thinker import Thinker

from test_guidelines import SAMPLE, docx, paragraph
from test_template import mogrt  # noqa: F401

KEY = "AIza" + "TajnyKluczKtoregoNieWolnoPokazac1234"
FILM = "aaaaaaaaaaa"


class World:
    def __init__(self, places, store, make_remote=None):
        self.places, self.store, self.revealed, self.picked = places, store, [], None
        self.settings = Settings(places.settings_file)
        self.settings.update({"gemini_keys": [KEY], "render_folder": "/gdzies/rolki"})
        self.pipeline = Pipeline(places, self.settings, store, steps=None)
        self.thinker = Thinker(self.settings, places, store)
        self.downloader = Downloader(places, self.settings, store)
        self.app = App(places, self.settings, store, self.pipeline, self.thinker, self.downloader, reveal=self.revealed.append, choose_folder=self.choose,
                       models=self.models, make_remote=make_remote)
        self.server = make_server(self.app, 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def choose(self, prompt):
        self.asked = prompt
        return self.picked

    def models(self, key):
        if "Zly" in key:
            raise gemini.GeminiKeyError("Gemini nie przyjmuje klucza.")
        return ["gemini-9-pro", "gemini-9-flash"]

    def call(self, method, path, body=None, headers=None, raw=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {**({"Content-Type": "application/json"} if method == "POST" else {}), **(headers or {})}
        connection.request(method, path, raw if raw is not None else (json.dumps(body or {}) if method == "POST" else None), headers)
        response = connection.getresponse()
        content = response.read()
        connection.close()
        kind = response.getheader("Content-Type") or ""
        return response.status, json.loads(content) if "json" in kind else content.decode()

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body, **kw)

    def film_with_reel(self, **fields):
        self.store.add_film(FILM, f"https://www.youtube.com/watch?v={FILM}")
        self.store.update_film(FILM, title="Film", status="done", moments={"windows": {}, "done": True})
        self.store.add_shorts(FILM, [{"title": "TYTUŁ", "start_s": 10, "end_s": 50}])
        short = self.store.shorts(FILM)[0]
        self.store.update_short(short["id"], **{"status": "done", "opening": {"kind": "cold_open", "start_s": 10, "end_s": 50, "hook": {"start_s": 1, "end_s": 4}}, **fields})
        return short["id"]


@pytest.fixture
def w(places, store):
    world = World(places, store)
    yield world
    world.server.shutdown()


def test_screen_and_its_files(w):
    for path, word in (("/", "Short Manager"), ("/app.js", "api/state"), ("/style.css", "color")):
        status, content = w.get(path)
        assert status == 200 and word in content


@pytest.mark.parametrize("path", ["/../settings.py", "/%2e%2e/settings.py", "/server.py", "/api/nic", "/web/index.html"])
def test_nothing_else_is_served(w, path):
    assert w.get(path)[0] == 404


def test_whole_way_through_the_api(w):
    status, answer = w.post("/api/films", {"text": f"https://youtu.be/{FILM} bzdura"})
    assert status == 200 and answer == {"added": [FILM], "existing": [], "bad": ["bzdura"]}
    state = w.get("/api/state")[1]
    assert state["films"][0]["id"] == FILM and state["films"][0]["status"] == "queued" and state["films"][0]["shorts"] == []
    assert state["version"] == VERSION
    assert w.post(f"/api/films/{FILM}/remove")[0] == 200
    assert w.get("/api/state")[1]["films"] == []


def test_reel_on_the_screen(w):
    w.film_with_reel(file="/tajne/miejsce/TYTUŁ.mp4")
    reel = w.get("/api/state")[1]["films"][0]["shorts"][0]
    assert reel["length"] == 43 and reel["opening"] == "cold_open" and reel["title"] == "TYTUŁ"
    assert "file" not in reel and "/tajne" not in json.dumps(reel)


def test_new_title(w):
    short = w.film_with_reel()
    assert w.post(f"/api/shorts/{short}/title", {"title": "nowy"})[0] == 200
    assert w.store.short(short)["title"] == "NOWY" and w.store.short(short)["status"] == "queued"
    status, answer = w.post(f"/api/shorts/{short}/title", {"title": " "})
    assert status == 400 and answer["error"] == "Wpisz tytuł."


def test_retry(w):
    short = w.film_with_reel(status="error")
    assert w.post(f"/api/films/{FILM}/retry")[0] == 200
    assert w.store.short(short)["status"] == "queued"


def test_reveal_only_what_the_program_made(w, tmp_path):
    file = tmp_path / "TYTUŁ.mp4"
    file.write_bytes(b"x")
    short = w.film_with_reel(file=str(file))
    assert w.post(f"/api/shorts/{short}/reveal", {"file": "/etc/passwd"})[0] == 200
    assert w.revealed == [str(file)]
    file.unlink()
    assert w.post(f"/api/shorts/{short}/reveal")[0] == 404
    assert w.post("/api/shorts/999/reveal")[0] == 404
    assert len(w.revealed) == 1


@pytest.mark.parametrize("headers", [{"Host": "zly.pl"}, {"Host": "zly.pl:8770"}, {"Origin": "https://zly.pl"}, {"Origin": "null"}])
def test_strangers_are_refused(w, headers):
    assert w.get("/api/state", headers=headers)[0] == 403
    assert w.post("/api/films", {"text": f"https://youtu.be/{FILM}"}, headers=headers)[0] == 403
    assert not w.store.films()


def test_own_page_is_let_in(w):
    assert w.get("/api/state", headers={"Host": f"localhost:{w.port}", "Origin": f"http://localhost:{w.port}"})[0] == 200


def test_only_json_is_accepted(w):
    good = json.dumps({"text": f"https://youtu.be/{FILM}"})
    assert w.post("/api/films", raw=good, headers={"Content-Type": "text/plain"})[0] == 415
    assert w.post("/api/films", raw="{zle")[0] == 400
    assert w.post("/api/films", raw="[1]")[0] == 400
    assert w.post("/api/films", {"text": 5})[0] == 400
    assert w.post("/api/films", raw="x" * 300_000)[0] == 413
    assert not w.store.films()


def test_key_never_leaves_the_program(w):
    w.store.log("Shorts", f"klucz {KEY}")
    w.post("/api/settings", {"add_gemini_key": "AIza" + "DrugiKluczTezTajny999999999999995678"})
    for path in ("/api/state", "/api/settings", "/api/journal", "/"):
        content = json.dumps(w.get(path)[1])
        assert KEY not in content and "DrugiKlucz" not in content
    keys = w.get("/api/settings")[1]["gemini_keys"]
    assert keys == {"count": 2, "tails": ["1234", "5678"]}


def test_adding_and_removing_keys(w):
    status, answer = w.post("/api/settings", {"add_gemini_key": "AIzaZlyKlucz"})
    assert status == 400 and "nie przyjmuje" in answer["error"]
    assert w.post("/api/settings", {"add_gemini_key": KEY})[0] == 400  # już jest
    assert w.settings.get("gemini_keys") == [KEY]
    assert w.post("/api/settings", {"remove_gemini_key": "1234"})[0] == 200
    assert w.settings.get("gemini_keys") == []


def test_model(w):
    assert w.get("/api/models")[1]["models"] == ["gemini-9-pro", "gemini-9-flash"]
    assert w.post("/api/settings", {"model": "gemini-9-pro"})[0] == 200
    chosen = w.settings.get("shorts_models")
    assert chosen[0] == "gemini-9-pro" and chosen[1:] == gemini.DEFAULT_MODELS
    assert w.get("/api/settings")[1]["model"] == "gemini-9-pro"
    w.post("/api/settings", {"model": ""})
    assert w.settings.get("shorts_models") == [] and w.get("/api/settings")[1]["model"] == ""


def test_settings_that_do_not_exist(w):
    assert w.post("/api/settings", {"work_folder": "/etc"})[0] == 400
    assert w.post("/api/settings", {"gemini_keys": ["x"]})[0] == 400
    assert w.settings.get("gemini_keys") == [KEY]


def test_folder_is_picked_in_a_system_window(w, tmp_path):
    w.picked = str(tmp_path)
    assert w.post("/api/settings/choose-folder", {"which": "render_folder"})[1]["render_folder"] == str(tmp_path)
    w.picked = None  # anulowane
    assert w.post("/api/settings/choose-folder", {"which": "render_folder"})[1]["render_folder"] == str(tmp_path)


def test_problems_are_named_at_the_top(w, monkeypatch):
    assert w.get("/api/state")[1]["problems"] == []
    monkeypatch.setattr(places_module, "volume_ready", lambda path: False)
    w.settings.update({"render_folder": "", "gemini_keys": []})
    text = " ".join(p["text"] for p in w.get("/api/state")[1]["problems"])
    assert "dysk" in text and "folder" in text and "klucz" in text


def test_reels_waiting_for_the_folder_are_a_problem(w):
    w.film_with_reel(status="waiting_folder")
    assert "niedostępny" in w.get("/api/state")[1]["problems"][0]["text"]


def test_journal(w):
    w.store.log("Shorts", "Coś się stało", why="bo tak", todo="Zrób to", details="szczegóły")
    entry, = w.get("/api/journal")[1]["entries"]
    assert (entry["what"], entry["todo"]) == ("Coś się stało", "Zrób to")


IDEA = {"title": "Utknąłem", "format": "Ciasno", "length_s": 40, "first_second": {"frame": "TAJNY KADR", "sentence": "b", "caption": "c"},
        "steps": [{"from_s": 0, "to_s": 40, "see": "x", "say": "y"}], "context": "k", "ending": "z", "to_check": [], "checklist": [],
        "facts": [{"text": "Fakt.", "quote": "cytat", "source_title": "Artykuł", "source_url": "https://pl.wikipedia.org/wiki/A"}]}


def with_idea(w):
    w.store.finish_idea_job(w.store.add_idea_job(""), [IDEA, {**IDEA, "title": "Drugi"}])
    return w.store.ideas()[0]["id"]


def test_list_of_ideas_has_only_names(w):
    idea = with_idea(w)
    status, answer = w.get("/api/ideas")
    assert status == 200 and [i["title"] for i in answer["ideas"]] == ["Utknąłem", "Drugi"] and answer["jobs"] == []
    assert "TAJNY KADR" not in json.dumps(answer)
    status, whole = w.get(f"/api/ideas/{idea}")
    assert status == 200 and whole["body"]["first_second"]["frame"] == "TAJNY KADR" and "https://pl.wikipedia.org/wiki/A" in whole["text"]


def test_asking_for_ideas(w):
    assert w.post("/api/ideas", {"topic": "jaskinie"})[0] == 200
    job, = w.get("/api/ideas")[1]["jobs"]
    assert (job["topic"], job["status"]) == ("jaskinie", "queued") and "work" not in job
    w.store.update_idea_job(job["id"], status="error", message="Nie ma klucza.")
    w.post(f"/api/idea-jobs/{job['id']}/retry")
    assert w.get("/api/ideas")[1]["jobs"][0]["status"] == "queued"
    w.post(f"/api/idea-jobs/{job['id']}/cancel")
    assert w.get("/api/ideas")[1]["jobs"] == []


def test_idea_can_be_done_undone_and_removed(w):
    idea = with_idea(w)
    done = lambda: [i["done"] for i in w.get("/api/ideas")[1]["ideas"]]  # noqa: E731
    w.post(f"/api/ideas/{idea}/done")
    assert done() == [True, False]
    w.post(f"/api/ideas/{idea}/undone")
    assert done() == [False, False]
    w.post(f"/api/ideas/{idea}/remove")
    assert done() == [False]
    for call in (w.get(f"/api/ideas/{idea}"), w.post(f"/api/ideas/{idea}/done"), w.get("/api/ideas/999"), w.post(f"/api/ideas/{idea}/reveal")):
        assert call[0] == 404


def test_guidelines_can_be_replaced_and_restored(w):
    def send(data):
        return w.post("/api/guidelines", {"file": base64.b64encode(data).decode()})
    assert w.get("/api/settings")[1]["guidelines"] == {"title": "", "points": 0, "previous": False}
    assert send(SAMPLE)[0] == 200
    assert w.get("/api/settings")[1]["guidelines"] == {"title": "Zasady na próbę", "points": 2, "previous": False}
    assert send(b"to nie Word") == (400, {"error": "To nie jest dokument Word (.docx)."})
    assert w.post("/api/guidelines", {"file": "%%%"})[0] == 400
    assert w.post("/api/guidelines/restore")[0] == 400
    big = docx(paragraph("Nowe"), "<!--" + "".join(random.choices("abcdefgh", k=900_000)) + "-->")
    assert len(big) > 250_000 and send(big)[1]["guidelines"] == {"title": "Nowe", "points": 0, "previous": True}
    assert w.post("/api/guidelines/restore")[1]["guidelines"]["title"] == "Zasady na próbę"


def test_models_for_films_and_ideas_are_separate(w):
    w.post("/api/settings", {"ideas_model": "gemini-9-pro"})
    view = w.get("/api/settings")[1]
    assert (view["model"], view["ideas_model"]) == ("", "gemini-9-pro") and w.settings.get("ideas_models")[0] == "gemini-9-pro"
    w.post("/api/settings", {"ideas_model": ""})
    assert w.settings.get("ideas_models") == []


def test_new_key_or_model_ends_waiting_for_the_limit(w):
    w.store.add_film(FILM, "https://youtu.be/x")
    for change in ({"add_gemini_key": KEY[:-4] + "9999"}, {"model": "gemini-9-pro"}, {"ideas_model": "gemini-9-pro"}):
        film, job = FILM, w.store.add_idea_job("jaskinie")
        for update, row in ((w.store.update_film, film), (w.store.update_idea_job, job)):
            update(row, status="waiting", message="Limit.", retry_at=9e12)
        assert w.post("/api/settings", change)[0] == 200
        assert not w.store.film(film)["retry_at"] and not w.store.idea_job(job)["retry_at"]


# --- Downloader ---

REEL = "https://www.tiktok.com/@ktos/video/6742501081818877190"


def test_link_is_checked_before_downloading(w, monkeypatch):
    card = {"url": REEL, "title": "Film", "qualities": []}
    monkeypatch.setattr(w.downloader, "look", lambda text: {**card, "text": text})
    assert w.post("/api/links", {"text": REEL}) == (200, {**card, "text": REEL})


@pytest.mark.parametrize("error, status", [(links.BadLink("Zły link."), 400), (youtube.VideoUnavailable("Film jest prywatny."), 400),
                                           (youtube.DownloadFailed("Pobieranie się zerwało."), 502)])
def test_link_that_cannot_be_used_is_explained(w, monkeypatch, error, status):
    def refuse(text):
        raise error
    monkeypatch.setattr(w.downloader, "look", refuse)
    assert w.post("/api/links", {"text": REEL}) == (status, {"error": str(error)})
    assert w.store.journal() == []


def test_download_from_order_to_file(w, tmp_path):
    status, answer = w.post("/api/downloads", {"url": REEL, "kind": "mp4", "lines": 1080})
    assert status == 200
    row = w.get("/api/downloads")[1]["downloads"][0]
    assert (row["id"], row["platform"], row["kind"], row["lines"], row["status"], row["saved"]) == (answer["id"], "TikTok", "mp4", 1080, "queued", 0)
    assert "files" not in row
    assert w.post(f"/api/downloads/{answer['id']}/reveal")[0] == 404
    file = tmp_path / "Film.mp4"
    file.write_bytes(b"x")
    w.store.update_download(answer["id"], status="done", files=[str(file)])
    assert w.post(f"/api/downloads/{answer['id']}/reveal")[0] == 200 and w.revealed == [str(file)]
    assert w.post(f"/api/downloads/{answer['id']}/remove")[0] == 200 and w.get("/api/downloads")[1]["downloads"] == [] and file.exists()


@pytest.mark.parametrize("body", [{"url": REEL, "kind": "exe", "lines": 1080}, {"url": "https://vimeo.com/1", "kind": "mp4", "lines": 1080},
                                  {"url": REEL, "kind": "mp4", "lines": "1080"}, {"url": REEL, "kind": "mp4", "lines": True}, {"url": REEL, "kind": "mp4"}, {}])
def test_wrong_download_order_is_refused(w, body):
    assert w.post("/api/downloads", body)[0] == 400 and w.store.downloads() == []


def test_folder_for_downloads(w, places, tmp_path):
    assert w.get("/api/settings")[1]["downloads_folder"] == str(places.downloads)
    w.store.add_download(REEL, "TikTok", "", "mp4", 1080)
    w.store.update_download(1, status="waiting", retry_at=9e9)
    w.picked = str(tmp_path)
    status, view = w.post("/api/settings/choose-folder", {"which": "downloads_folder"})
    assert (status, view["downloads_folder"], view["render_folder"]) == (200, str(tmp_path), "/gdzies/rolki") and "pobrane" in w.asked
    assert w.store.download(1)["retry_at"] is None
    assert w.post("/api/settings/choose-folder", {"which": "gemini_keys"})[0] == 400


def test_page_may_show_only_its_own_pictures(w):
    connection = http.client.HTTPConnection("127.0.0.1", w.port, timeout=5)
    connection.request("GET", "/")
    policy = connection.getresponse().getheader("Content-Security-Policy")
    connection.close()
    assert "img-src 'self' data:" in policy and "default-src 'self'" in policy and "http" not in policy


# --- zdjęcia, szablon i folder na filmy ---

def sent(data):
    return {"file": base64.b64encode(data).decode()}


def test_photos_in_settings(w, places, monkeypatch):
    (places.faces / "Mój Patec.jpg").write_bytes(b"\xff\xd8obraz")
    assert w.get("/api/settings")[1]["faces"] == ["Mój Patec.jpg"]
    connection = http.client.HTTPConnection("127.0.0.1", w.port, timeout=5)
    connection.request("GET", "/api/faces/M%C3%B3j%20Patec.jpg")
    answer = connection.getresponse()
    assert (answer.status, answer.getheader("Content-Type"), answer.read()) == (200, "image/jpeg", b"\xff\xd8obraz")
    connection.close()
    assert w.get("/api/faces/..%2Fustawienia.json")[0] == 404 and w.get("/api/faces/nie_ma.jpg")[0] == 404
    monkeypatch.setattr(photos, "add", lambda folder, data: (folder / "nowe.jpg").write_bytes(data))
    assert w.post("/api/faces", sent(b"x" * 300_000))[1]["faces"] == ["Mój Patec.jpg", "nowe.jpg"]
    assert w.post("/api/faces/M%C3%B3j%20Patec.jpg/remove")[1]["faces"] == ["nowe.jpg"]
    assert w.post("/api/faces/nie_ma.jpg/remove")[0] == 404


def test_photo_that_is_no_good_is_explained(w):
    status, answer = w.post("/api/faces", sent(b"to nie zdjecie"))
    assert status == 400 and "odczytać" in answer["error"] and w.store.journal() == []


def test_template_in_settings(w, places, mogrt, monkeypatch):
    monkeypatch.setattr(template, "missing", lambda found: ["czcionka Veneer-Regular"])
    assert w.get("/api/template")[1] == {"title": "", "missing": [], "previous": False}
    assert w.post("/api/template", sent(b"zle"))[0] == 400
    assert w.post("/api/template", sent(mogrt.read_bytes()))[1] == {"title": "STARY (TYTUŁ) COŚ", "missing": ["czcionka Veneer-Regular"], "previous": False}
    assert w.post("/api/template/restore")[0] == 400
    w.post("/api/template", sent(mogrt.read_bytes()))
    assert w.post("/api/template/restore")[1]["previous"] is True


def test_folder_for_films_moves_only_when_nothing_is_going_on(w, places, tmp_path):
    old, new = places.films, tmp_path / "nowy dysk"
    new.mkdir()
    w.picked = str(new)
    assert w.get("/api/settings")[1]["work_folder"] == str(places.work)
    short = w.film_with_reel()
    film = old / f"{FILM}.mp4"
    film.write_bytes(b"film")
    w.store.update_film(FILM, file=str(film))
    for change, back in ((lambda: w.store.update_film(FILM, status="queued"), lambda: w.store.update_film(FILM, status="done")),
                         (lambda: w.store.update_short(short, status="waiting_folder"), lambda: w.store.update_short(short, status="done")),
                         (lambda: w.store.add_download("u", "TikTok", "", "mp4", 1080), lambda: w.store.update_download(1, status="done"))):
        change()
        status, answer = w.post("/api/settings/choose-folder", {"which": "work_folder"})
        assert status == 409 and "kolej" in answer["error"] and places.films == old
        back()
    status, view = w.post("/api/settings/choose-folder", {"which": "work_folder"})
    assert (status, view["work_folder"], view["downloads_folder"]) == (200, str(new), str(new / "pobrane"))
    assert places.films == new / "filmy" and places.films.is_dir() and w.settings.get("work_folder") == str(new)
    assert film.exists()  # dotychczasowe filmy zostają na miejscu…
    w.post(f"/api/films/{FILM}/remove")
    assert not film.exists()  # …i dalej znikają razem z wpisem


def test_folder_for_films_must_be_writable(w, places, tmp_path):
    locked = tmp_path / "zamkniety"
    locked.mkdir(mode=0o500)
    w.picked = str(locked)
    status, answer = w.post("/api/settings/choose-folder", {"which": "work_folder"})
    assert status == 400 and "zapis" in answer["error"] and w.settings.get("work_folder") == "" and places.films.is_dir()


def test_switches_for_shorts(w):
    names = ("captions", "cut_silence", "mute_curses")
    assert [w.get("/api/settings")[1][name] for name in names] == [False] * 3
    for name in names:
        assert w.post("/api/settings", {name: "1"})[1][name] is True and w.settings.get(name) is True
    assert w.post("/api/settings", {"captions": ""})[1]["captions"] is False and w.settings.get("cut_silence") is True
    assert w.post("/api/settings", {"captions": "może"})[0] == 400 and w.settings.get("captions") is False


def test_updates_on_the_screen(w):
    view = w.get("/api/updates")[1]
    assert view["can"] is False and view["version"] == w.get("/api/state")[1]["version"] == view["history"][0]["version"]
    assert w.get("/api/state")[1]["update"] == {"ready": None, "news": None}
    did = []
    for action in ("ask", "install", "seen"):
        setattr(w.app.updates, action, lambda action=action: did.append(action))
    for path in ("check", "install", "seen"):
        assert w.post(f"/api/updates/{path}")[1]["version"] == view["version"]
    assert did == ["ask", "install", "seen"] and w.post("/api/updates/inne")[0] == 404


def test_clicks_and_file_downloads_postpone_the_update_but_the_screen_does_not(w, tmp_path):
    touched = []
    w.app.updates.touched = lambda: touched.append(1)
    for path in ("/", "/api/state", "/api/settings", "/api/updates"):
        w.get(path)
    assert not touched
    w.post("/api/settings", {"captions": "1"})
    assert len(touched) == 1
    file = tmp_path / "rolka.mp4"
    file.write_bytes(b"film")
    w.get(f"/api/shorts/{w.film_with_reel(file=str(file))}/file")
    assert len(touched) == 2


def test_menu_bar_says_what_is_going_on(w):
    doing = lambda: (w.get("/api/state")[1]["doing"], w.get("/api/state")[1]["busy"])
    assert doing() == ("Nic się nie dzieje", False)
    w.store.add_film(FILM, "https://youtu.be/x")
    w.store.update_film(FILM, title="Rowerem przez góry", status="waiting")
    assert doing() == ("Czeka: 1", False)
    w.pipeline._current = FILM
    assert doing() == ("Film: Rowerem przez góry", True)
    w.pipeline._current, w.downloader._current = None, 5
    assert doing() == ("Pobieram plik", True)
    w.downloader._current, w.thinker._current = None, 7
    assert doing() == ("Wymyślam pomysły", True)
    w.thinker._current = None
    w.settings.update({"render_folder": ""})
    assert doing() == ("Wybierz folder na gotowe rolki.", False)
