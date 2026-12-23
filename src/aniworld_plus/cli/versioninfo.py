"""Version of this install and the latest Plus release on GitHub.

Kept apart from web.version because importing aniworld_plus.web loads Flask.
"""

from __future__ import annotations

from ..appinfo import PROJECT_REPO, RELEASES_API, RELEASES_PAGE  # noqa: F401


def local_version() -> str:
    """Installed package version, else the one in pyproject.toml when run from source."""
    from ..appinfo import get_version

    return get_version() or ""


class ReleaseCheckFailed(Exception):
    pass


def latest_release(timeout: float = 5.0) -> dict:
    """{"tag", "version", "url"} of the newest GitHub release.

    Uses the same request as ``aniworldplus --check-update``.
    """
    from ..appinfo import check_for_update

    check = check_for_update(timeout=timeout, installed="")
    if check.error or not check.latest:
        raise ReleaseCheckFailed(check.error or "no release found")
    return {"tag": f"v{check.latest}", "version": check.latest, "url": check.url}


def compare(current: str, latest: str) -> int | None:
    """-1 older, 0 same, 1 newer than the release; None when not comparable.

    A local build suffix (``5.8.4+local46``) counts as that release.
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
