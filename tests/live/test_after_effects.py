"""Prawdziwy After Effects i prawdziwy szablon. Uruchamiać ręcznie: python -m pytest tests/live/test_after_effects.py"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from shortmanager import media, template  # noqa: E402

MOGRT = Path.home() / "Library/Application Support/Short Manager 1/szablon.mogrt"
pytestmark = pytest.mark.skipif(not MOGRT.exists(), reason="brak szablonu na tym Macu")


def test_nothing_is_missing():
    assert template.missing(template.Template(MOGRT)) == []


def test_two_titles_give_two_pictures(tmp_path):
    t = template.Template(MOGRT)
    pictures = [template.render(t, title, tmp_path, tmp_path / "wzor.json") for title in ("PIERWSZY TYTUŁ", "ZAŻÓŁĆ GĘŚLĄ JAŹŃ (NAPRAWDĘ)")]
    assert template._fingerprint(pictures[0]) != template._fingerprint(pictures[1])
    media.run_ffmpeg(["-i", str(pictures[0]), str(tmp_path / "k.jpg")])
    info = media.probe(tmp_path / "k.jpg")
    assert (info["width"], info["height"]) == (2160, 3840)
