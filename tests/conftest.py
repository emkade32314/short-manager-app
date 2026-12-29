import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shortmanager.places import Places  # noqa: E402
from shortmanager.store import Store  # noqa: E402


@pytest.fixture
def places(tmp_path):
    p = Places(support=tmp_path / "wsparcie", work=tmp_path / "dane")
    p.ensure()
    return p


@pytest.fixture
def store(places):
    return Store(places.support / "stan.db")
