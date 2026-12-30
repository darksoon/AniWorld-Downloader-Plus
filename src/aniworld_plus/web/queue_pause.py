"""Pause the download queue by hand, by time window or on throttling.

Four reasons can hold the queue back, checked in this order:

* ``manual``   - the pause button on the queue page
* ``disk``     - the target disk is full, the worker waits for room
* ``throttle`` - the worker saw a site throttle us and backs off for a while
* ``window``   - downloads are only allowed in a daily time window

The pause button and the window are stored in a small JSON file so they
survive a restart. A throttle pause lives in memory only: after a restart the
next download simply finds out again.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

FILE = "homelab_queue_pause.json"
_lock = threading.Lock()
_throttle_until = 0.0
_throttle_site = ""
_disk_full = False
_WINDOW_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")

# What a throttled site answers. Captcha timeouts and dropped connections are
# not in here on purpose: waiting does not help with those.
_THROTTLE_MARKS = (
    "too many requests",
    "rate limit",
)
# 429 only as an HTTP status, never as part of a title or URL ("episode-429")
_THROTTLE_STATUS_RE = re.compile(
    r"(?:\bhttp(?:/[\d.]+)?|\bstatus(?:[ _]code)?|\berror(?: code)?)[\s:=]*429\b"
    r"|\b429 (?:client error|too many)",
    re.IGNORECASE,
)
THROTTLE_STREAK = 2  # this many throttled episodes in a row trigger a pause
THROTTLE_STEPS = (300, 600, 1200)  # seconds, one step further per pause in an item


def _path() -> Path:
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / FILE


def _load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    window = data.get("window") or ""
    try:
        override_until = float(data.get("override_until") or 0)
    except (TypeError, ValueError, OverflowError):
        override_until = 0.0  # a hand-edited or damaged file must not stop the queue
    if not math.isfinite(override_until):
        override_until = 0.0
    return {
        "paused": bool(data.get("paused")),
        "window": window if isinstance(window, str) and valid_window(window) else "",
        "override_until": override_until,
    }


def _save(data: dict) -> None:
    path = _path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def valid_window(value: str) -> bool:
    """'' switches the window off, otherwise HH:MM-HH:MM with two different times."""
    if value == "":
        return True
    match = _WINDOW_RE.match(value or "")
    return bool(match) and value[:5] != value[6:]


def _window_state(window: str, now: datetime):
    """(inside, next_start) for a daily window that may run past midnight."""
    start_h, start_m, end_h, end_m = (int(x) for x in _WINDOW_RE.match(window).groups())
    start = now.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    end = now.replace(hour=end_h, minute=end_m, second=0, microsecond=0)
    if start <= end:
        inside = start <= now < end
    else:  # e.g. 23:00-07:00
        inside = now >= start or now < end
    next_start = start if now < start else start + timedelta(days=1)
    return inside, next_start


def is_throttle_error(text) -> bool:
    low = str(text or "").lower()
    return any(mark in low for mark in _THROTTLE_MARKS) or bool(
        _THROTTLE_STATUS_RE.search(low)
    )


def throttle(step: int, site: str = "") -> float:
    """Back off after throttling. Returns how many seconds the pause lasts."""
    global _throttle_until, _throttle_site
    seconds = THROTTLE_STEPS[min(max(step, 0), len(THROTTLE_STEPS) - 1)]
    with _lock:
        _throttle_until = time.time() + seconds
        _throttle_site = site
    return seconds


def set_disk_full(full: bool) -> None:
    """The worker waits for free space, or found some again."""
    global _disk_full
    with _lock:
        _disk_full = bool(full)


def blocked(now: float | None = None):
    """None when downloads may run, else {"reason", "until"} (until may be None)."""
    now = time.time() if now is None else now
    state = _load()
    if state["paused"]:
        return {"reason": "manual", "until": None}
    with _lock:
        if _disk_full:
            return {"reason": "disk", "until": None}
        if _throttle_until > now:
            return {
                "reason": "throttle",
                "until": _throttle_until,
                "site": _throttle_site,
            }
    if state["window"] and state["override_until"] <= now:
        inside, next_start = _window_state(state["window"], datetime.fromtimestamp(now))
        if not inside:
            return {"reason": "window", "until": next_start.timestamp()}
    return None


def state() -> dict:
    data = _load()
    return {
        "paused": data["paused"],
        "window": data["window"],
        "blocked": blocked(),
    }


def set_paused(paused: bool) -> None:
    with _lock:
        data = _load()
        data["paused"] = bool(paused)
        _save(data)


def set_window(window: str) -> None:
    if not valid_window(window):
        raise ValueError("window must be HH:MM-HH:MM or empty")
    with _lock:
        data = _load()
        data["window"] = window
        data["override_until"] = 0
        _save(data)


def run_now() -> None:
    """Lift every pause for now: the button, a throttle back-off, and the window
    until it would open by itself."""
    global _throttle_until
    with _lock:
        data = _load()
        data["paused"] = False
        data["override_until"] = 0
        if data["window"]:
            inside, next_start = _window_state(data["window"], datetime.now())
            if not inside:
                data["override_until"] = next_start.timestamp()
        _save(data)
        _throttle_until = 0.0
