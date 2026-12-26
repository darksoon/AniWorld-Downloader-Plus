"""Which titles of the "New Animes" row are only announced so far.

AniWorld lists a title as new as soon as its page exists, often weeks before
the first episode. The front page does not say so, only the page of the title
does. Those pages are read once in the background, the row itself never waits.
"""

import contextlib
import json
import os
import re
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

from ..config import ANIWORLD_CONFIG_DIR, GLOBAL_SESSION
from ..logger import get_logger
from ..models.aniworld_to.markup import announced

logger = get_logger(__name__)

RECHECK = 6 * 3600  # an announced title may get episodes or another date
RECHECK_DUE = 3600  # its day has come
RETRY = 900  # the page did not answer
FORGET = 60 * 86400

_SERIES_RE = re.compile(r"https://aniworld\.to/anime/(?:stream/)?[^/?#]+/?")
_lock = threading.Lock()
_known = None  # url -> {"date": "" | ISO date | None (is out), "at": time}
_failed = {}  # url -> time
_worker = None


def _file():
    return Path(ANIWORLD_CONFIG_DIR) / "browse_rows" / "announced.json"


def _load():
    global _known
    if _known is None:
        try:
            data = json.loads(_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        _known = {
            url: entry
            for url, entry in (data.items() if isinstance(data, dict) else ())
            if isinstance(entry, dict)
            and isinstance(entry.get("at"), (int, float))
            and isinstance(entry.get("date"), (str, type(None)))
        }
    return _known


def _save(data):
    path = _file()
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(tmp, path)
    except OSError as exc:
        logger.debug("Announced titles could not be kept: %s", exc)
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)


def _due(url, now):
    """Whether the page of this title has to be read (again)."""
    if now - _failed.get(url, 0) < RETRY:
        return False
    entry = _known.get(url)
    if entry is None:
        return True
    if entry["date"] is None:  # episodes do not disappear again
        return False
    came = entry["date"] and entry["date"] <= date.today().isoformat()
    return now - entry["at"] >= (RECHECK_DUE if came else RECHECK)


def _read(url):
    response = GLOBAL_SESSION.get(url, timeout=15)
    response.raise_for_status()
    return announced(response.text)


def _work(urls):
    from .completeness import _pace

    for url in urls:
        _pace()
        try:
            found = _read(url)
        except Exception as exc:
            logger.info("Announced: %s not read (%s)", url, type(exc).__name__)
            with _lock:
                _failed[url] = time.time()
            continue
        with _lock:
            _failed.pop(url, None)
            _known[url] = {"date": found, "at": time.time()}
    with _lock:
        limit = time.time() - FORGET
        for url in [u for u, entry in _known.items() if entry["at"] < limit]:
            del _known[url]
        data = dict(_known)
    _save(data)


def mark(items):
    """(items, checking): announced titles carry ``upcoming`` and come last.

    ``upcoming`` is the ISO date of the first episode, "" without one. While
    ``checking`` is true, asking again in a few seconds knows more.
    """
    global _worker

    now = time.time()
    with _lock:
        known = _load()
        urls = [
            item["url"] for item in items if _SERIES_RE.fullmatch(item.get("url") or "")
        ]
        due = [url for url in dict.fromkeys(urls) if _due(url, now)]
        if due and not (_worker and _worker.is_alive()):
            _worker = threading.Thread(
                target=_work, args=(due,), name="aniworld-announced", daemon=True
            )
            _worker.start()
        checking = any(url not in known for url in due)
        marked = []
        for item in items:
            found = known.get(item.get("url"), {}).get("date")
            marked.append(item if found is None else {**item, "upcoming": found})
    # Out first, then by day, those without a day last; else the site's order
    marked.sort(key=lambda item: ("upcoming" in item, item.get("upcoming") or "9999"))
    return marked, checking
