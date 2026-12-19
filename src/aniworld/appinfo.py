"""Version of this build and the update check against its GitHub releases.

Importing this module has no side effects. Only ``check_for_update`` goes to
the network, and only when it is called (``aniworldplus --check-update``).
"""

import json
import re
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _package_version
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Where releases of this build are published (the update check asks there).
PROJECT_REPO = "darksoon/AniWorld-Downloader-Plus"
RELEASES_API = f"https://api.github.com/repos/{PROJECT_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{PROJECT_REPO}/releases"

# Exit codes of "aniworldplus --check-update" and "aniworldplus version --check"
EXIT_UP_TO_DATE = 0
EXIT_UPDATE_AVAILABLE = 1
EXIT_CHECK_FAILED = 3


def get_version():
    """Installed package version, falling back to pyproject when run from source."""
    try:
        installed = _package_version("aniworld-plus")
        if installed:
            return installed
    except PackageNotFoundError:
        try:  # an install from before the rename
            installed = _package_version("aniworld")
            if installed:
                return installed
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
        return match.group(1) if match else None
    return None


VERSION = get_version()


def public_version(value):
    """Drop a local suffix such as "+homelab46" and a leading "v"."""
    text = str(value or "").strip().lstrip("vV").lstrip(".")
    return text.split("+", 1)[0]


@dataclass
class UpdateCheck:
    installed: str | None
    latest: str | None
    url: str = RELEASES_PAGE
    error: str | None = None

    @property
    def update_available(self):
        if not self.installed or not self.latest:
            return False
        from packaging.version import InvalidVersion
        from packaging.version import parse as parse_version

        try:
            return parse_version(public_version(self.latest)) > parse_version(
                public_version(self.installed)
            )
        except InvalidVersion:
            return False


def fetch_latest_release(timeout=5):
    """Return (version, page URL) of the newest GitHub release of this build."""
    request = Request(
        RELEASES_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "aniworld-update-check",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    tag = public_version(payload.get("tag_name") or payload.get("name") or "")
    if not tag:
        raise ValueError("the latest release has no version tag")
    return tag, payload.get("html_url") or RELEASES_PAGE


def check_for_update(timeout=5, installed=None):
    """Compare the installed version with the newest release; never raises."""
    installed = VERSION if installed is None else installed
    try:
        latest, url = fetch_latest_release(timeout=timeout)
    except HTTPError as exc:
        if exc.code == 404:
            reason = "no published release found (or the repository is private)"
        else:
            reason = f"GitHub answered HTTP {exc.code}"
        return UpdateCheck(installed, None, error=reason)
    except (URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
        reason = getattr(exc, "reason", None) or exc
        return UpdateCheck(installed, None, error=str(reason))
    return UpdateCheck(installed, latest, url=url)


def update_exit_code(check) -> int:
    """0 up to date, 1 an update is available, 3 the check failed."""
    if check.error or not check.latest:
        return EXIT_CHECK_FAILED
    return EXIT_UPDATE_AVAILABLE if check.update_available else EXIT_UP_TO_DATE
