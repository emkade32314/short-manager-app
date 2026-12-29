import shutil

import pytest

from shortmanager import faces, photos
from shortmanager.photos import BadPhoto

BIG, SMALL = {"x": 0.3, "y": 0.2, "w": 0.4, "h": 0.5}, {"x": 0.0, "y": 0.0, "w": 0.03, "h": 0.05}


def tidy(source, out):
    if source.read_bytes().startswith(b"zle"):
        return False
    shutil.copyfile(source, out)
    return True


def add(places, data, seen):
    return photos.add(places.faces, data, tidy=tidy, detect=lambda paths: [seen])


def test_photo_with_one_face_goes_in(places):
    name = add(places, b"foto", [BIG, SMALL])  # ktoś malutki w tle nie przeszkadza
    assert name.endswith(".jpg") and (places.faces / name).read_bytes() == b"foto" and photos.names(places.faces) == [name]


@pytest.mark.parametrize("data, seen, why", [(b"zle", [BIG], "odczytać"), (b"foto", [], "nie widać"), (b"foto", [SMALL], "nie widać"), (b"foto", [BIG, {**BIG, "h": 0.3}], "kilka")])
def test_photo_that_would_spoil_the_base_is_refused(places, data, seen, why):
    with pytest.raises(BadPhoto, match=why):
        add(places, data, seen)
    assert list(places.faces.iterdir()) == []


def test_same_photo_twice_is_one_photo(places):
    assert add(places, b"foto", [BIG]) == add(places, b"foto", [BIG]) and len(photos.names(places.faces)) == 1


def test_base_has_a_limit(places):
    for number in range(faces.MAX_PHOTOS):
        add(places, b"foto%d" % number, [BIG])
    with pytest.raises(BadPhoto, match="Usuń"):
        add(places, b"jeszcze", [BIG])


def test_only_photos_from_the_base_can_be_taken_or_removed(places):
    name = add(places, b"foto", [BIG])
    (places.support / "ustawienia.json").write_text("tajne")
    (places.faces / ".ukryte.jpg").write_bytes(b"x")
    for wrong in ("../ustawienia.json", "..", "", ".ukryte.jpg", "nie_ma.jpg", str(places.settings_file)):
        with pytest.raises(BadPhoto):
            photos.find(places.faces, wrong)
        with pytest.raises(BadPhoto):
            photos.remove(places.faces, wrong)
    assert photos.find(places.faces, name).read_bytes() == b"foto"
    photos.remove(places.faces, name)
    assert photos.names(places.faces) == [] and places.settings_file.exists()


def test_helper_reads_a_real_picture_and_forgets_where_it_was_taken(tmp_path):
    from shortmanager import media
    png, out = tmp_path / "duze.png", tmp_path / "out.jpg"
    media.run_ffmpeg(["-f", "lavfi", "-i", "color=red:s=3000x2000", "-frames:v", "1", str(png)])
    assert photos._tidy(png, out)
    facts = media.probe(out)
    assert max(facts["width"], facts["height"]) == 1280 and out.read_bytes()[:2] == b"\xff\xd8" and b"GPS" not in out.read_bytes()
    assert not photos._tidy(tmp_path / "nie_ma", out) and faces.detect_faces([tmp_path / "duze.png"]) == [[]]
