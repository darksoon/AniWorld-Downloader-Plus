"""Homelab: episodes the user never wants (idea from MediaForge's gap ignore).

An ignored episode no longer counts as missing in the completeness check and
is never queued by "Download missing" or AutoSync. Stored as a small JSON list
of normalized episode URLs next to the report.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from ..providers import normalize_url

_FILE = "homelab_ignored_episodes.json"
_lock = threading.Lock()


def _path() -> Path:
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / _FILE


def _norm(url: str) -> str:
    try:
        return normalize_url(url)
    except Exception:
        return url.strip()


def load() -> set[str]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {u for u in data if isinstance(u, str)} if isinstance(data, list) else set()


def _save(urls: set[str]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(sorted(urls)), encoding="utf-8")
    tmp.replace(path)


def set_ignored(urls, ignored: bool) -> int:
    """Add or remove URLs; returns how many are ignored afterwards."""
    with _lock:
        current = load()
        wanted = {_norm(u) for u in urls if isinstance(u, str) and u.strip()}
        current = (current | wanted) if ignored else (current - wanted)
        _save(current)
        return len(current)


def split(urls):
    """(kept, ignored) keeping the order of ``urls``."""
    ignored_set = load()
    kept, dropped = [], []
    for url in urls:
        (dropped if _norm(url) in ignored_set else kept).append(url)
    return kept, dropped
