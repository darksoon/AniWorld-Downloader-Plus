"""Files the user says are fine although the check reports them (#22).

The length check guesses "cut off" from the other episodes of the season, and
that guess is sometimes wrong (a recap, a shorter finale). An ignored file is
no longer reported. The entry holds the file's size and change time, so a
file that is replaced or changed is judged again.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

_FILE = "homelab_ignored_files.json"
_lock = threading.Lock()


def _path() -> Path:
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / _FILE


def _load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _stamp(path: Path):
    info = path.stat()
    return [info.st_size, round(info.st_mtime, 3)]


def set_ignored(path, ignored: bool) -> None:
    path = Path(path)
    with _lock:
        data = _load()
        if ignored:
            data[str(path)] = _stamp(path)
        else:
            data.pop(str(path), None)
        _save(data)


def is_ignored(path, data=None) -> bool:
    data = _load() if data is None else data
    stamp = data.get(str(path))
    if not stamp:
        return False
    try:
        size, mtime = _stamp(Path(path))
    except OSError:
        return False
    return stamp[0] == size and abs(stamp[1] - mtime) <= 1


def split(folder, problems):
    """(kept, ignored names): broken-file problems the user ignored drop out."""
    data = _load()
    if not data:
        return problems, []
    kept, ignored = [], []
    for problem in problems:
        if (
            problem.get("kind") == "broken"
            and problem.get("file")
            and is_ignored(Path(folder) / problem["file"], data)
        ):
            ignored.append(problem["file"])
            continue
        kept.append(problem)
    return kept, ignored
