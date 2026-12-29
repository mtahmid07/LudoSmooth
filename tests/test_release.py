"""Keeps the version number and the changelog in step."""
import re
from pathlib import Path

from app import __version__
from app.main import health

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_semantic_and_reported():
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    assert health()["version"] == __version__


def test_changelog_describes_the_current_version():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{__version__}]" in changelog


def test_web_assets_carry_the_current_version():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert re.findall(r"/static/[\w.]+\?v=([\d.]+)", page) == [__version__] * 5
