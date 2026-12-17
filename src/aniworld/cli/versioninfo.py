"""Version of this install and the latest Plus release on GitHub.

Kept apart from web.version because importing aniworld.web loads Flask.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

PROJECT_REPO = "darksoon/AniWorld-Downloader-Plus"
RELEASES_API = f"https://api.github.com/repos/{PROJECT_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{PROJECT_REPO}/releases"


def local_version() -> str:
    """Installed package version, else the one in pyproject.toml when run from source."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        found = version("aniworld")
        if found:
            return found
    except PackageNotFoundError:
        pass
    except Exception:
        pass
    for parent in Path(__file__).resolve().parents:
        pyproject = parent / "pyproject.toml"
        if not pyproject.exists():
            continue
        try:
            match = re.search(
                r'^\s*version\s*=\s*"([^"]+)"',
                pyproject.read_text(encoding="utf-8"),
                re.MULTILINE,
            )
        except OSError:
            break
        return match.group(1) if match else ""
    return ""


class ReleaseCheckFailed(Exception):
    pass


def latest_release(timeout: float = 5.0) -> dict:
    """{"tag", "version", "url", "published_at"} of the newest GitHub release."""
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    request = Request(
        RELEASES_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "aniworld-cli",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except HTTPError as exc:
        if exc.code == 404:
            raise ReleaseCheckFailed("no public release found") from exc
        raise ReleaseCheckFailed(f"GitHub answered HTTP {exc.code}") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ReleaseCheckFailed(f"GitHub not reachable ({reason})") from exc
    tag = str(payload.get("tag_name") or "")
    return {
        "tag": tag,
        "version": tag.lstrip("vV"),
        "url": payload.get("html_url") or RELEASES_PAGE,
        "published_at": payload.get("published_at"),
    }


def compare(current: str, latest: str) -> int | None:
    """-1 older, 0 same, 1 newer than the release; None when not comparable.

    A local build suffix (``5.8.4+homelab46``) counts as that release.
    """
    if not current or not latest:
        return None
    try:
        from packaging.version import InvalidVersion, Version
    except ImportError:  # pragma: no cover - packaging is a dependency
        return 0 if current == latest else None
    try:
        mine = Version(current)
        theirs = Version(latest)
    except InvalidVersion:
        return 0 if current == latest else None
    mine_public = Version(mine.public)
    theirs_public = Version(theirs.public)
    if mine_public < theirs_public:
        return -1
    if mine_public > theirs_public:
        return 1
    return 0
