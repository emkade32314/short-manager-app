import pytest

from shortmanager import delivery

@pytest.fixture
def ready(tmp_path):
    path = tmp_path / "gotowe" / "a1.mp4"
    path.parent.mkdir()
    path.write_bytes(b"rolka")
    return path


def test_file_lands_under_its_title(ready, tmp_path):
    folder = tmp_path / "rolki"
    folder.mkdir()
    assert delivery.deliver(ready, folder, "ZGUBIŁ KASK?! 1/2") == folder / "ZGUBIŁ KASK ! 1 2.mp4"
    assert [p.name for p in folder.iterdir()] == ["ZGUBIŁ KASK ! 1 2.mp4"]
    assert not ready.exists()


def test_taken_name_is_never_overwritten(ready, tmp_path):
    folder = tmp_path / "rolki"
    folder.mkdir()
    (folder / "TYTUŁ.mp4").write_bytes(b"stara")
    (folder / "TYTUŁ (2).mp4").write_bytes(b"stara 2")
    assert delivery.deliver(ready, folder, "TYTUŁ").name == "TYTUŁ (3).mp4"
    assert (folder / "TYTUŁ.mp4").read_bytes() == b"stara"


@pytest.mark.parametrize("folder", ["/Volumes/Nie ma takiego dysku/rolki", "", "nie-istnieje"])
def test_unavailable_folder_keeps_the_reel(ready, tmp_path, folder):
    where = tmp_path / folder if folder == "nie-istnieje" else folder
    with pytest.raises(delivery.FolderUnavailable):
        delivery.deliver(ready, where, "TYTUŁ")
    assert ready.read_bytes() == b"rolka"


def test_share_that_drops_during_copying_keeps_the_reel(ready, tmp_path, monkeypatch):
    def drops(source, target):
        target.write_bytes(b"ro")
        raise OSError("Socket is not connected")
    monkeypatch.setattr(delivery, "_copy", drops)
    folder = tmp_path / "rolki"
    folder.mkdir()
    with pytest.raises(delivery.FolderUnavailable):
        delivery.deliver(ready, folder, "TYTUŁ")
    assert ready.exists() and not list(folder.iterdir())


def test_file_keeps_its_type(tmp_path):
    song = tmp_path / "7.mp3"
    song.write_bytes(b"dzwiek")
    folder = tmp_path / "pobrane"
    folder.mkdir()
    assert delivery.deliver(song, folder, "Piosenka").name == "Piosenka.mp3"
    song.write_bytes(b"dzwiek")
    assert delivery.deliver(song, folder, "Piosenka").name == "Piosenka (2).mp3"
