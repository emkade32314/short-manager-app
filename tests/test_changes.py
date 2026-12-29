import tomllib
from pathlib import Path

from shortmanager import VERSION, changes

ROOT = Path(__file__).resolve().parent.parent


def test_versions_with_their_changes():
    text = "# Lista zmian\n\nwstęp\n\n## 1.0.1 (2027-01-03)\n\n- Pierwsza\n- Druga,\n  dłuższa\n\n## 1.0.0\n- Start\n"
    assert changes.read(text) == [{"version": "1.0.1", "date": "2027-01-03", "changes": ["Pierwsza", "Druga, dłuższa"]},
                                  {"version": "1.0.0", "date": "", "changes": ["Start"]}]
    assert changes.read("") == [] and changes.points("Opis\n- jedno\n* drugie\n") == ["jedno", "drugie"]


def test_newer():
    assert changes.newer("1.0.10", "1.0.9") and changes.newer("v2.0.0", "1.9.9")
    for other in ("1.0.9", "1.0.8", "1.0", "1.1.0-beta", "najnowsza", ""):
        assert not changes.newer(other, "1.0.9"), other


def test_this_version_is_described_everywhere():
    newest = changes.history()[0]
    assert newest["version"] == VERSION == tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert newest["changes"] and newest["date"]
