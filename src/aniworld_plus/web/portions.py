"""Load parked episodes bit by bit, as far as the site hands them out.

A site gives out a number of episodes before it asks for a captcha, and after
a break it does so again. Parked episodes used to wait for somebody to solve
one. Now the idle queue looks once an hour: it loads what comes without a
captcha and stops at the first one the site wants. No captcha is opened here.
"""

from __future__ import annotations

import json
import os
import time
from urllib.parse import urlsplit

from ..logger import get_logger
from . import db

logger = get_logger(__name__)

INTERVAL = 3600  # seconds between two portions from the same site
START_DELAY = 600  # after a start, so a restart loop asks nobody for anything
MAX_FACTOR = 6  # a site that gives nothing is asked less and less often
# A swap and a repair keep their own books about the files they wait for
_OWN_BOOKS = ("upgrade", "repair")
# Nobody sits in front of a download these queue: no captcha window for them
_UNATTENDED = ("autosync", "watchlist")

_started = time.monotonic()
_not_before = {}  # site -> time.monotonic() of its next portion
_empty = {}  # site -> portions in a row that brought nothing
_behind = {}  # queue id -> portions that brought nothing, those go last


def enabled():
    return os.environ.get("ANIWORLD_QUEUE_PORTIONS", "1") == "1"


def unattended(item):
    """True for a download that parks at once instead of opening a captcha."""
    return bool(item.get("portion")) or (
        enabled() and item.get("source") in _UNATTENDED
    )


def _site(item):
    try:
        entry = json.loads(item["episodes"])[0]
    except (ValueError, IndexError, KeyError, TypeError):
        return ""
    url = entry.get("url") if isinstance(entry, dict) else entry
    return (urlsplit(str(url or "")).hostname or "").removeprefix("www.")


def _candidates():
    return [
        item
        for item in db.parked_items()
        if item["source"] not in _OWN_BOOKS or item["total_episodes"] == 1
    ]


def _wait_until(site):
    return max(_not_before.get(site, 0), _started + START_DELAY)


def claim():
    """The parked item whose turn it is, marked as running, or None."""
    if not enabled():
        return None
    now = time.monotonic()
    items = [i for i in _candidates() if _wait_until(_site(i)) <= now]
    items.sort(key=lambda i: (_behind.get(i["id"], 0), i["position"], i["id"]))
    for item in items:
        if db.claim_parked(item["id"]):
            return {**item, "status": "running", "portion": True}
    return None


def finished(item, loaded, asked):
    """Note how a portion went. ``asked``: the site wanted a captcha."""
    site = _site(item)
    if loaded:
        _empty.pop(site, None)
        _behind.pop(item["id"], None)
    else:
        _empty[site] = _empty.get(site, 0) + 1
        _behind[item["id"]] = _behind.get(item["id"], 0) + 1
    if asked or not loaded:
        factor = min(2 ** _empty.get(site, 0), MAX_FACTOR)
        _not_before[site] = time.monotonic() + INTERVAL * factor
    logger.info("Portion of queue item %s: %d episode(s) loaded", item["id"], loaded)


def next_times():
    """Queue id -> seconds until its site is asked again."""
    if not enabled():
        return {}
    now = time.monotonic()
    return {i["id"]: max(0, round(_wait_until(_site(i)) - now)) for i in _candidates()}
