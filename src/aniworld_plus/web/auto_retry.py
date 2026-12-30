"""Give a failed download another try once some time has passed.

A hoster in maintenance or a dropped connection is over a few hours later, yet
the item stayed in the queue as failed until somebody pressed "retry". The
waiting times are the ones Auto-Sync uses (``history.FAILURE_PAUSE_HOURS``),
and after ``MAX_FAILURES`` failures in a row an episode is left to a human.
"""

from __future__ import annotations

import json
import os

from ..logger import get_logger
from ..providers import normalize_url
from . import db, error_explain, history

logger = get_logger(__name__)

INTERVAL = 600  # seconds between two looks at the failed items
MAX_FAILURES = 4  # the download itself and three more tries
MAX_AGE_DAYS = 3  # older failures were left alone on purpose
# A swap and a repair decide for themselves when they start again
_OWN_RULES = ("upgrade", "repair")
# Somebody has to be there for a captcha, waiting does not solve it
_NEEDS_SOMEBODY = {"captcha"}


def enabled():
    return os.environ.get("ANIWORLD_QUEUE_AUTO_RETRY", "1") == "1"


def _failed_urls(item):
    """The episodes to try again, or [] when waiting does not help this item."""
    try:
        errors = json.loads(item["errors"] or "[]")
    except ValueError:
        return []
    urls = []
    for error in errors:
        if not isinstance(error, dict) or not error.get("url"):
            return []
        cause = error_explain.explain(error.get("error"))
        if not cause["retryable"] or cause["cause"] in _NEEDS_SOMEBODY:
            return []
        urls.append(error["url"])
    return urls


def due(now=None):
    """Ids of the queue items whose failed episodes may be tried again."""
    found = []
    for item in db.failed_items(MAX_AGE_DAYS):
        if item["source"] in _OWN_RULES:
            continue
        urls = _failed_urls(item)
        if not urls:
            continue
        streaks = history.failure_streaks(urls, now=now)
        # Loaded meanwhile, or never recorded: nothing to go by
        if any(url not in streaks for url in urls):
            continue
        if any(n >= MAX_FAILURES or waiting for n, waiting in streaks.values()):
            continue
        busy = db.active_episode_urls(
            item["series_url"], item["language"], item["custom_path_id"]
        )
        if any(normalize_url(url) in busy for url in urls):
            continue
        found.append(item["id"])
    return found


def run():
    """Queue what is due. Returns the number of items."""
    if not enabled():
        return 0
    count = 0
    for queue_id in due():
        if db.requeue_failed_episodes(queue_id):
            logger.info("Queue item %s failed earlier, trying it again", queue_id)
            count += 1
    return count
