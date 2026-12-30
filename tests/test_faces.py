import base64
import re

import pytest

from shortmanager import faces, media

DURATION = 1000.0


class World:
    """Udawany film: w których sekundach widać dużą twarz i w których jest to Patec."""

    def __init__(self, tmp_path, patec, others=(), forgets=(), fools_first=(), covered=(), needs_company=False, torn=()):
        self.patec, self.others, self.forgets, self.tmp = patec, others, forgets, tmp_path
        self.fools_first, self.covered, self.needs_company, self.torn = fools_first, covered, needs_company, torn
        self.asked, self.requests = [], 0
        self.refs = tmp_path / "twarze"
        self.refs.mkdir()
        (self.refs / "a.jpg").write_bytes(b"wzor")

    @staticmethod
    def inside(second, spans):
        return any(a <= second <= b for a, b in spans)

    def grab(self, video, times, out_dir, width=640, crop=None):
        self.crop = crop
        out_dir.mkdir(parents=True, exist_ok=True)
        found = {}
        for t in times:
            if 0 <= t < DURATION:
                found[t] = out_dir / f"{t}.jpg"
                found[t].write_text(str(t))
        return found

    def detect(self, paths):
        seen = []
        for p in paths:
            t = float(p.read_text())
            big = self.inside(t, self.patec) or self.inside(t, self.others)
            seen.append([{"x": 0.3, "y": 0.2, "w": 0.3, "h": 0.4}] if big else [{"x": 0.3, "y": 0.2, "w": 0.02, "h": 0.03}])
        return seen

    def ask(self, parts, skip_models=(), **options):
        self.requests += 1
        groups = "ktos_inny" in parts[-1]["text"]
        model = next(m for m in ("m1", "m2") if m not in skip_models)
        answer, stranger_seen = [], False
        for label, picture in zip(parts, parts[1:]):
            number = re.fullmatch(r"Ujęcie (\d+):", label.get("text", ""))
            if number:
                t = float(base64.b64decode(picture["inlineData"]["data"]))
                self.asked.append(t)
                stranger_seen |= not self.inside(t, self.patec)
                if not self.inside(t, self.forgets):
                    yes = self.inside(t, self.patec) or (model == "m1" and self.inside(t, self.fools_first))
                    answer.append({"nr": int(number[1]), "patec": yes, "score": 9 if yes else 2, "zaslonieta": self.inside(t, self.covered)})
        if model == "m2" and (not groups or self.needs_company and not stranger_seen):
            answer = [{**entry, "patec": False} for entry in answer]
        if groups:
            answer = {"patec": [e["nr"] for e in answer if e["patec"]], "ktos_inny": [e["nr"] for e in answer if not e["patec"]] + list(self.torn)}
        return answer, model

    def openings(self):
        return faces.Openings(self, self.refs, "film.mp4", DURATION, self.tmp / "k", visible="iw:ih", closeup=lambda frame, face, out: frame, detect=self.detect, grab=self.grab,
                              quiet=lambda video, a, b, default=None: (a + b) / 2 if default is None else default)

    def find(self, *shorts):
        return self.openings().find_all(list(shorts))


def short(start=100.0, end=140.0, latest=None, part=None):
    return {"start_s": start, "end_s": end, "latest_start_s": start if latest is None else latest, "part": part}


def test_moment_that_already_starts_with_patec(tmp_path):
    w = World(tmp_path, patec=[(95, 200)])
    assert w.find(short()) == [{"kind": "natural", "start_s": 100.0, "end_s": 140.0, "hook": None}]
    assert w.requests == 2  # pytanie i potwierdzenie innym modelem


def test_start_moves_only_as_far_as_the_story_allows(tmp_path):
    found, = World(tmp_path, patec=[(104, 110)]).find(short(latest=105))
    assert found["kind"] == "shifted" and 104 <= found["start_s"] <= 105


def test_start_does_not_move_past_the_limit_but_gets_a_hook(tmp_path):
    found, = World(tmp_path, patec=[(106, 114)]).find(short(latest=103))
    assert found["kind"] == "cold_open" and found["start_s"] == 100
    assert 106 <= found["hook"]["start_s"] <= 114
    assert 2.5 <= found["hook"]["end_s"] - found["hook"]["start_s"] <= 4.5


def test_hook_from_another_part_of_the_film(tmp_path):
    found, = World(tmp_path, patec=[(500, 520)]).find(short())
    assert found["kind"] == "cold_open" and 500 <= found["hook"]["start_s"] <= 520


def test_someone_else_is_never_enough(tmp_path):
    assert World(tmp_path, patec=[], others=[(0, 1000)]).find(short()) == [None]


def test_frame_missing_from_the_answer_counts_as_no(tmp_path):
    assert World(tmp_path, patec=[(99, 101)], forgets=[(0, 1000)]).find(short()) == [None]


def test_hooks_do_not_repeat_and_run_out_honestly(tmp_path):
    w = World(tmp_path, patec=[(500, 506), (700, 706)])
    found = w.find(short(100, 140), short(200, 240), short(300, 340), short(400, 440), short(800, 840))
    hooks = [f["hook"]["start_s"] for f in found if f]
    assert len(hooks) >= 2 and None in found
    assert all(abs(a - b) >= 2.5 for i, a in enumerate(hooks) for b in hooks[i + 1:])


def test_flashes_do_not_use_up_the_tries(tmp_path):
    """W szybko ciętym filmie twarz często znika po chwili. To widać bez pytania Gemini, więc szuka się dalej."""
    w = World(tmp_path, patec=[*((t, t + 0.4) for t in range(200, 500, 12)), (701, 706)])
    found, = w.find(short())
    assert found and found["hook"]["start_s"] >= 701 and w.requests <= 4


def test_part_two_never_moves_its_start(tmp_path):
    found, = World(tmp_path, patec=[(141, 143), (155, 160)]).find(short(140, 180, latest=145, part="PART 2"))
    assert found["kind"] == "cold_open" and found["start_s"] == 140


def test_part_one_keeps_its_ending(tmp_path):
    o = World(tmp_path, patec=[(95, 200)]).openings()
    o.quiet = lambda video, a, b, default=None: a
    assert o.find_all([short(part="PART 1")])[0]["end_s"] == 140


def test_hook_does_not_show_what_comes_right_after_it(tmp_path):
    assert World(tmp_path, patec=[(103, 107)]).find(short()) == [None]


def test_small_faces_are_not_sent_to_gemini(tmp_path):
    w = World(tmp_path, patec=[(100, 101)])
    w.find(short())
    assert all(100 <= t <= 101 for t in w.asked)


def test_whole_film_costs_a_handful_of_requests(tmp_path):
    w = World(tmp_path, patec=[(a, a + 6) for a in range(20, 980, 30)], others=[(0, 1000)])
    found = w.find(*(short(s, s + 40) for s in range(7, 900, 65)))
    assert all(found) and w.requests <= 12


def test_frames_show_what_the_viewer_will_see(tmp_path):
    w = World(tmp_path, patec=[(95, 200)])
    w.find(short())
    assert w.crop == "iw:ih"


def test_empty_photo_base_is_said_out_loud(tmp_path):
    w = World(tmp_path, patec=[(95, 200)])
    (w.refs / "a.jpg").unlink()
    with pytest.raises(faces.NoPhotos):
        w.openings()


def test_no_shorts_no_questions(tmp_path):
    w = World(tmp_path, patec=[])
    assert w.find() == [] and w.requests == 0


def test_one_convinced_model_is_not_enough(tmp_path):
    assert World(tmp_path, patec=[], others=[(0, 1000)], fools_first=[(0, 1000)]).find(short()) == [None]


@pytest.mark.parametrize("patec", [[(95, 200)], [(500, 520)]], ids=["naturalny", "wstawka"])
def test_every_question_shows_other_people_too(tmp_path, patec):
    """gemini-3.1-flash-lite wśród samych ujęć Pateca potrafi orzec, że nie ma go nigdzie."""
    found, = World(tmp_path, patec, others=[(600, 700)], needs_company=True).find(short())
    assert found


def test_shot_put_in_both_groups_is_not_confirmed(tmp_path):
    assert World(tmp_path, patec=[(95, 200)], torn=range(1, 100)).find(short()) == [None]


def test_covered_face_does_not_open_a_reel(tmp_path):
    found, = World(tmp_path, patec=[(95, 200)], covered=[(95, 101)]).find(short(latest=104))
    assert found["kind"] == "shifted" and found["start_s"] > 101


def test_closeup_shows_the_face_next_to_the_frame(tmp_path):
    frame = tmp_path / "k.jpg"
    media.run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=960x800", "-frames:v", "1", str(frame)])
    for face in ({"x": 0.4, "y": 0.3, "w": 0.1, "h": 0.2}, {"x": 0.9, "y": -0.02, "w": 0.2, "h": 0.5}):
        info = media.probe(faces.closeup(frame, face, tmp_path / "z.jpg"))
        assert (info["width"], info["height"]) == (640 + 768, 640)


@pytest.mark.parametrize("seen, good", [({0: True, 0.5: True}, True), ({0: False, 0.5: True}, False), ({0: True, 0.5: False}, False), ({0: True}, False)])
def test_finished_reel_must_open_with_a_face(tmp_path, seen, good):
    """Ostatnia kontrola nie wierzy żadnym sekundom z wcześniejszych kroków, tylko patrzy na gotowy plik."""
    def grab(video, times, out, width, crop):
        assert (video, crop) == ("rolka.mp4", "2160:1822")
        return {t: t for t in times if t in seen}

    def detect(frames):
        return [[{"x": 0.4, "y": 0.2, "w": 0.2, "h": 0.4 if seen[t] else 0.05}] for t in frames]
    assert faces.opens_with_face("rolka.mp4", "2160:1822", tmp_path, grab=grab, detect=detect) is good
