"""Is there a newer release, and what is new in it?

The server asks GitHub, twice a day at most, so the browsers of the users never
contact it. ANIWORLD_UPDATE_CHECK=0 turns that off.
"""

import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

from packaging.version import InvalidVersion
from packaging.version import parse as parse_version

from ..appinfo import PROJECT_REPO, RELEASES_PAGE, get_version, public_version
from ..logger import get_logger

logger = get_logger(__name__)

RELEASES_LIST = f"https://api.github.com/repos/{PROJECT_REPO}/releases?per_page=30"
KEEP_SECONDS = 12 * 3600
RETRY_SECONDS = 30 * 60  # after a failed attempt
MAX_NOTES = 10  # releases shown to somebody who skipped many

_lock = threading.Lock()
_cache = {"until": 0.0, "releases": []}


def enabled():
    return os.environ.get("ANIWORLD_UPDATE_CHECK", "1").strip() != "0"


def _fetch(timeout=6):
    request = Request(
        RELEASES_LIST,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "aniworld-update-check",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def split_notes(body):
    """{"de": ..., "en": ...} from the two language sections of a release text."""
    notes = {"de": "", "en": ""}
    parts = re.split(r"^###\s+(.*)$", str(body or ""), flags=re.MULTILINE)
    for heading, text in zip(parts[1::2], parts[2::2], strict=False):
        text = text.split("**Full Changelog**")[0].strip()
        if "Deutsch" in heading:
            notes["de"] = text
        elif "English" in heading:
            notes["en"] = text
    return {lang: text or notes["en"] or notes["de"] for lang, text in notes.items()}


def _read(payload):
    """The published releases, newest first."""
    found = []
    for entry in payload if isinstance(payload, list) else []:
        if not isinstance(entry, dict) or entry.get("draft") or entry.get("prerelease"):
            continue
        version = public_version(entry.get("tag_name"))
        try:
            order = parse_version(version)
        except InvalidVersion:
            continue
        found.append(
            (
                order,
                {
                    "version": version,
                    "date": str(entry.get("published_at") or "")[:10],
                    "notes": split_notes(entry.get("body")),
                },
            )
        )
    found.sort(key=lambda pair: pair[0], reverse=True)
    return [release for _, release in found]


def _releases():
    with _lock:
        if time.monotonic() < _cache["until"]:
            return _cache["releases"]
        try:
            _cache["releases"] = _read(_fetch())
            keep = KEEP_SECONDS
        except Exception as exc:  # offline, rate limit: the old answer stays
            logger.info("Update check failed: %s", type(exc).__name__)
            keep = RETRY_SECONDS
        _cache["until"] = time.monotonic() + keep
        return _cache["releases"]


def how_to_update():
    """The command that fits this installation."""
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return "git pull && docker compose up -d --build"
    if "pipx" in Path(sys.prefix).parts:
        return "pipx upgrade aniworld-plus"
    return f'python -m pip install -U "git+https://github.com/{PROJECT_REPO}.git"'


def state():
    """What the page shows next to the version number."""
    installed = public_version(get_version())
    result = {
        "enabled": enabled(),
        "installed": installed,
        "latest": "",
        "available": False,
        "releases": [],
        "command": how_to_update(),
        "url": RELEASES_PAGE,
    }
    releases = _releases() if result["enabled"] else []
    if not releases:
        return result
    result["latest"] = releases[0]["version"]
    try:
        own = parse_version(installed)
    except InvalidVersion:
        return result
    newer = [r for r in releases if parse_version(r["version"]) > own]
    result["available"] = bool(newer)
    # Up to date: show what came with the version that is running
    current = [r for r in releases if parse_version(r["version"]) == own]
    result["releases"] = newer[:MAX_NOTES] or current
    return result
