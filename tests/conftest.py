import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shortmanager.places import Places  # noqa: E402
from shortmanager.store import Store  # noqa: E402


@pytest.fixture(autouse=True)
def roomy_disk(monkeypatch):
    """Wynik testów nie może zależeć od tego, ile miejsca ma akurat dysk tego Maca."""
    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(total=1e12, used=5e11, free=5e11))


@pytest.fixture
def places(tmp_path):
    p = Places(support=tmp_path / "wsparcie", work=tmp_path / "dane")
    p.ensure()
    return p


@pytest.fixture
def store(places):
    return Store(places.support / "stan.db")
