"""Refuse to start a download onto a nearly full disk.

Idea from MediaForge (GPL-3.0). A download that
runs the disk full half way leaves a broken file and can take the database
down with it, so the worker checks the free space before it starts and fails
the item with a clear "disk full" message instead.
"""

from __future__ import annotations

import math
import os
import shutil
from pathlib import Path


def min_free_bytes() -> int:
    """ANIWORLD_MIN_FREE_GB, default 5 GB; 0 switches the check off."""
    try:
        gigabytes = float(os.environ.get("ANIWORLD_MIN_FREE_GB", "5"))
        if not math.isfinite(gigabytes):
            raise ValueError(gigabytes)
        return max(0, int(gigabytes * 1024**3))
    except (ValueError, OverflowError):
        return 5 * 1024**3


def existing_parent(path) -> Path:
    """The path itself or its nearest parent that exists."""
    current = Path(path)
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def free_bytes(path) -> int | None:
    try:
        return shutil.disk_usage(existing_parent(path)).free
    except OSError:
        return None


def _lost_root(path):
    """The library ``path`` lies in when it is gone but was used before.

    Downloading anyway would fill the system disk underneath the mount point,
    which usually stays behind as an empty folder.
    """
    from . import history, paths

    for _name, _path_id, root in paths.download_roots():
        if not Path(path).is_relative_to(root):
            continue
        try:
            if any(root.iterdir()):
                return None
            changed = root.stat().st_mtime
        except FileNotFoundError:
            changed = None
        except OSError:  # its free space cannot be read either, see check()
            return None
        saved = history.last_saved(root)
        if saved is None:
            return None
        # Emptied by hand, the folder changed after the last download
        return root if changed is None or changed < saved else None
    return None


def is_full(text) -> bool:
    """Whether ``check`` found a full disk, not one that is gone."""
    return str(text or "").startswith("No space left")


def check(path) -> str | None:
    """None if there is room, else the error text for the queue item.

    A target that does not exist yet is fine (it gets created); a disk whose
    free space cannot be read at all (stale network mount) is refused.
    """
    from . import paths

    if path is None:
        # no explicit target: the default download path
        path = paths.default_download_path()
    lost = _lost_root(path)
    if lost:
        return f"Target not reachable: {lost} is gone, is the drive connected?"
    needed = min_free_bytes()
    if not needed:
        return None
    free = free_bytes(path)
    if free is None:
        return (
            f"Target not reachable: cannot read free space of {existing_parent(path)}"
        )
    if free >= needed:
        return None
    return (
        f"No space left on device: only {free / 1024**3:.1f} GB free in "
        f"{existing_parent(path)} (minimum {needed / 1024**3:.0f} GB, "
        "ANIWORLD_MIN_FREE_GB)"
    )
