"""Which series were watched in Jellyfin lately, to put them first.

Read only, with an API key of the server. Titles are matched by the name of
their folder: Jellyfin often sees the same files under another path.
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta

import niquests

from ..logger import get_logger

logger = get_logger(__name__)

DAYS = 60  # what was watched longer ago is not "right now" any more
EPISODES = 300  # last watched ones to look at per account
KEEP = 600  # seconds a result is used again
KEEP_ERROR = 60
TIMEOUT = 10

_lock = threading.Lock()
_held = {"for": None, "until": 0.0, "data": None}


def api_key():
    return os.getenv("ANIWORLD_JELLYFIN_API_KEY", "").strip()


def watched(fresh=False):
    """``{"on", "error", "titles": {folder name: {"at", "left"}}}``. Never raises.

    ``at``: when an episode was last watched, ``left``: episodes in the library
    that the same person has not seen yet.
    """
    from .auth import jellyfin_url

    url, key = jellyfin_url(), api_key()
    if not url or not key:
        return {"on": False, "error": None, "titles": {}}
    with _lock:
        if (
            not fresh
            and _held["for"] == (url, key)
            and time.monotonic() < _held["until"]
        ):
            return _held["data"]
        error, titles = None, {}
        try:
            titles = _load(url, key)
        except niquests.HTTPError as exc:
            status = getattr(exc.response, "status_code", None)
            error = "refused" if status in (401, 403) else "failed"
            logger.warning("Jellyfin: what was watched: HTTP %s", status)
        except (niquests.RequestException, OSError) as exc:
            error = "unreachable"
            logger.warning("Jellyfin: server not reachable: %s", type(exc).__name__)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            error = "failed"
            logger.warning("Jellyfin: unexpected answer: %s", exc)
        data = {"on": True, "error": error, "titles": titles}
        _held.update(
            {
                "for": (url, key),
                "until": time.monotonic() + (KEEP_ERROR if error else KEEP),
                "data": data,
            }
        )
        return data


def _load(url, key):
    # Without following redirects, the key is for this server only
    with niquests.Session() as session:
        session.headers["Authorization"] = f'MediaBrowser Token="{key}"'

        def get(path, **params):
            answer = session.get(
                url + path, params=params, timeout=TIMEOUT, allow_redirects=False
            )
            answer.raise_for_status()
            return answer.json()

        titles = {}
        for user in get("/Users"):
            for name, entry in _of_user(get, user["Id"]).items():
                if name not in titles or entry["at"] > titles[name]["at"]:
                    titles[name] = entry
        return titles


def _of_user(get, user_id):
    seen = get(
        "/Items",
        userId=user_id,
        includeItemTypes="Episode",
        recursive="true",
        filters="IsPlayed",
        sortBy="DatePlayed",
        sortOrder="Descending",
        limit=EPISODES,
        enableImages="false",
    )
    since = datetime.now(UTC) - timedelta(days=DAYS)
    last = {}
    for episode in seen.get("Items") or []:
        at = _time((episode.get("UserData") or {}).get("LastPlayedDate"))
        series = episode.get("SeriesId")
        if at and series and at >= since:
            last[series] = max(at, last.get(series, at))
    if not last:
        return {}
    ids = list(last)
    found = {}
    for start in range(0, len(ids), 50):  # the address must not get too long
        some = get(
            "/Items",
            userId=user_id,
            ids=",".join(ids[start : start + 50]),
            fields="Path",
            enableImages="false",
        )
        for series in some.get("Items") or []:
            name = re.split(r"[\\/]", str(series.get("Path") or "").rstrip("\\/"))[-1]
            if name:
                found[name] = {
                    "at": last[series["Id"]].isoformat(timespec="seconds"),
                    "left": (series.get("UserData") or {}).get("UnplayedItemCount")
                    or 0,
                }
    return found


def _time(text):
    """Jellyfin's time with its seven decimals, or None."""
    try:
        value = datetime.fromisoformat(re.sub(r"\.\d+", "", str(text)))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)
