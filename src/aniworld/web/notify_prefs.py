"""Homelab: per-series switch for the Telegram "new episodes" message.

On by default. The bell in the completeness check turns it off for one series.
The Telegram sender in the container (aniworld-fehler-melden) reads the same
file, so the format stays a plain JSON list of normalized series URLs that are
switched off.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from ..providers import normalize_url

FILE = "homelab_notify_off.json"
_lock = threading.Lock()


def _path() -> Path:
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / FILE


def _norm(url: str) -> str:
    try:
        return normalize_url(url)
    except Exception:
        return (url or "").strip()


def muted() -> set[str]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {u for u in data if isinstance(u, str)} if isinstance(data, list) else set()


def is_on(series_url: str) -> bool:
    return _norm(series_url) not in muted()


def set_on(series_url: str, on: bool) -> bool:
    url = _norm(series_url)
    if not url:
        raise ValueError("series_url missing")
    with _lock:
        current = muted()
        current = (current - {url}) if on else (current | {url})
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(sorted(current)), encoding="utf-8")
        tmp.replace(path)
    return on


def set_many(series_urls, on: bool) -> int:
    """Homelab: switch the bell for many series in one write."""
    urls = {_norm(u) for u in series_urls if u}
    urls.discard("")
    with _lock:
        current = muted()
        current = (current - urls) if on else (current | urls)
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(sorted(current)), encoding="utf-8")
        tmp.replace(path)
    return len(urls)
