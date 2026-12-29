"""Miejsca na dysku: gdzie leżą ustawienia, filmy i pliki robocze."""
import os
from dataclasses import dataclass
from pathlib import Path

PROGRAM = Path(__file__).resolve().parent.parent
TOOLS = PROGRAM / "bin"  # ffmpeg, helper i Node dołączone do programu


def bundle(file=__file__):
    """Aplikacja .app, w której leży program. None, gdy działa wprost ze źródeł."""
    return next((folder for folder in Path(file).resolve().parents if folder.suffix == ".app"), None)


def first_work_folder():
    """Gdzie trzymać filmy, zanim ktoś wybierze folder w Ustawieniach. Aplikacji nie wolno rosnąć ani znikać razem z nimi."""
    return Path.home() / "Movies/Short Manager" if bundle() else PROGRAM.parent / "dane"


def volume_ready(path):
    """Czy dysk, na którym leży ścieżka, jest podłączony. Niczego nie tworzy.

    Ścieżka na odłączonym dysku wygląda jak zwykły folder w /Volumes i dałoby się ją założyć
    na dysku systemowym, dlatego punkt montowania sprawdzamy osobno.
    """
    parts = Path(path).parts
    if len(parts) >= 3 and parts[1] == "Volumes":
        return os.path.ismount(Path(*parts[:3]))
    return True


@dataclass
class Places:
    support: Path  # ustawienia, baza zdjęć, szablon: małe pliki na dysku systemowym
    work: Path     # filmy i pliki robocze: duże, na dysku T7

    @property
    def settings_file(self):
        return self.support / "ustawienia.json"

    @property
    def state_file(self):
        return self.support / "stan.db"

    @property
    def faces(self):
        return self.support / "twarze"

    @property
    def template(self):
        return self.support / "szablon.mogrt"

    @property
    def template_before(self):
        return self.support / "szablon-poprzedni.mogrt"

    @property
    def guidelines(self):
        return self.support / "wytyczne.docx"

    @property
    def guidelines_before(self):
        return self.support / "wytyczne-poprzednie.docx"

    @property
    def films(self):
        return self.work / "filmy"

    @property
    def tmp(self):
        return self.work / "robocze"

    @property
    def ready(self):
        """Gotowe rolki, które czekają na niedostępny folder docelowy."""
        return self.work / "gotowe"

    @property
    def downloads(self):
        """Pliki z Downloadera, dopóki w Ustawieniach nie ma innego folderu."""
        return self.work / "pobrane"

    @property
    def disk_name(self):
        """Nazwa dysku z filmami, taka jak w Finderze."""
        return self.work.parts[2] if self.work.parts[1] == "Volumes" else "z filmami"

    def work_disk_ready(self):
        return volume_ready(self.work)

    def ensure(self):
        """Zakłada potrzebne foldery. Na odłączonym dysku nie zakłada niczego."""
        folders = [self.support, self.faces]
        if self.work_disk_ready():
            folders += [self.films, self.tmp, self.ready, self.downloads]
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
