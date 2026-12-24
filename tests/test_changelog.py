"""Every release says what changed: the release page is made from CHANGELOG.md."""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_the_version_has_its_notes():
    version = re.search(
        r'^version = "([^"]+)"',
        (ROOT / "pyproject.toml").read_text("utf-8"),
        re.MULTILINE,
    )[1]
    text = (ROOT / "CHANGELOG.md").read_text("utf-8")
    section = re.search(
        rf"^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert section, f"CHANGELOG.md has no notes for {version}"
    for language in ("Deutsch", "English"):
        notes = re.search(
            rf"^### [^\n]*{language}\n(.*?)(?=^### |\Z)",
            section[1],
            re.MULTILINE | re.DOTALL,
        )
        assert notes and "\n- " in notes[1], f"{version} has no notes in {language}"
