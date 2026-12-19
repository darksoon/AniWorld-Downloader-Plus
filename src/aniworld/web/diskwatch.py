"""Free disk space, measured off the request threads.

statvfs (and even a plain stat) on a stuck NFS or mergerfs mount can block
for minutes. A request thread caught in that never answers, and with a few
pollers (bell, sidebar, health) the web server runs out of threads. So one
background thread measures every library location and the download target,
and requests only ever read the last result.

A measurement that takes longer than ``TIMEOUT`` marks every disk as
unavailable until it returns; no second measurement is started meanwhile,
so a dead mount cannot pile up stuck threads either.
"""

from __future__ import annotations

import os
import shutil
import threading
import time

from ..logger import get_logger

logger = get_logger(__name__)

INTERVAL = 60  # seconds between two measurements
TIMEOUT = 20  # seconds a measurement may take before the disks count as stuck

# Tests (and anything else that wants it) measure inline instead
inline = False

_lock = threading.Lock()
_latest = None
_wake = threading.Event()
_started = False


def measure():
    """Measure every location now. Blocks as long as the disks do."""
    from . import disk_guard, library, paths

    locations = []
    for location in library.list_locations().get("locations", []):
        locations.append(
            {
                "label": location.get("label") or location.get("path") or "?",
                "path": location.get("path"),
                "exists": location.get("exists", True),
                "free": disk_guard.free_bytes(location["path"]),
                "device": _device(location["path"]),
            }
        )
    storage = None
    try:
        target = paths.default_download_path()
        key = str(target)
    except Exception as exc:
        logger.debug("diskwatch: no download path: %s", exc)
        target = key = None
    if target is not None:
        try:
            usage = shutil.disk_usage(disk_guard.existing_parent(target))
            storage = {"key": key, "total": usage.total, "free": usage.free}
        except OSError:
            storage = {"key": key, "total": 0, "free": None}
    return {
        "at": time.time(),
        "stuck": False,
        "locations": locations,
        "storage": storage,
    }


def _device(path):
    """Which filesystem a folder is on: libraries on one disk share its space."""
    from . import disk_guard

    try:
        return os.stat(disk_guard.existing_parent(path)).st_dev
    except (OSError, TypeError):
        return None


def _stuck(previous):
    """The last result with every disk unavailable: the measurement hangs."""
    previous = previous or {"locations": [], "storage": None}
    storage = previous.get("storage")
    return {
        "at": time.time(),
        "stuck": True,
        "locations": [
            {**loc, "free": None, "exists": False} for loc in previous["locations"]
        ],
        "storage": {**storage, "total": 0, "free": None} if storage else None,
    }


def _measure_once():
    global _latest
    done = threading.Event()
    box = {}

    def work():
        try:
            box["value"] = measure()
        except Exception:
            logger.exception("diskwatch: measuring the disks failed")
        finally:
            done.set()

    threading.Thread(
        target=work, name="aniworld-diskwatch-measure", daemon=True
    ).start()
    if not done.wait(TIMEOUT):
        logger.warning("diskwatch: a disk does not answer, marking storage unavailable")
        with _lock:
            _latest = _stuck(_latest)
        done.wait()  # never start a second one next to a stuck measurement
        logger.info("diskwatch: the disks answer again")
    if "value" in box:
        with _lock:
            _latest = box["value"]


def _loop():
    while True:
        try:
            _measure_once()
        except Exception:  # pragma: no cover - the thread must survive
            logger.exception("diskwatch: loop error")
        _wake.wait(INTERVAL)
        _wake.clear()


def ensure_started():
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="aniworld-diskwatch", daemon=True).start()


def refresh_soon():
    """Measure again now, e.g. after the download path changed."""
    _wake.set()


def snapshot():
    """The last measurement, or None before the first one finished. Never blocks
    (unless ``inline`` is set)."""
    if inline:
        return measure()
    ensure_started()
    with _lock:
        return _latest
