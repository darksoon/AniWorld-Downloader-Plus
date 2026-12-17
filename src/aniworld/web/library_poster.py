"""Poster thumbnails for the homelab library grid.

Jellyfin, Sonarr and Radarr leave a ``folder.jpg`` or ``poster.jpg`` in nearly
every title folder. The grid wants dozens of them at once, so each is scaled
down once with ffmpeg (no Pillow in the venv) and kept on disk, keyed on the
source path, size and mtime: a replaced poster gets a new thumbnail by itself.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import subprocess
import threading
from pathlib import Path

from ..config import ANIWORLD_CONFIG_DIR
from . import library

logger = logging.getLogger(__name__)

THUMB_DIR = ANIWORLD_CONFIG_DIR / "cache" / "posters"
THUMB_WIDTH = 300
MAX_THUMBS = 5000
# A few ffmpeg runs at once; the rest get the original right away instead of
# queueing up behind a lock and starving every other request of a thread.
_slots = threading.BoundedSemaphore(3)
_NAMES = ("poster", "folder", "cover")
_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def find_poster(folder: Path) -> Path | None:
    """The title's poster file, or None. Plain names first, then ``*-poster``.

    Links are skipped: a poster must never lead out of the library.
    """
    try:
        files = {
            p.name.lower(): p
            for p in folder.iterdir()
            if p.is_file() and not p.is_symlink()
        }
    except OSError:
        return None
    for name in _NAMES:
        for ext in _EXTS:
            hit = files.get(name + ext)
            if hit:
                return hit
    for lower, path in sorted(files.items()):
        if lower.endswith(tuple("-poster" + ext for ext in _EXTS)):
            return path
    return None


def _thumb_path(source: Path) -> Path:
    stat = source.stat()
    key = hashlib.sha1(
        f"{source}|{stat.st_size}|{stat.st_mtime_ns}".encode(), usedforsecurity=False
    ).hexdigest()
    return THUMB_DIR / key[:2] / f"{key}.jpg"


def _prune():
    """Keep the cache bounded: drop the oldest thumbnails past MAX_THUMBS."""
    try:
        files = sorted(THUMB_DIR.glob("*/*.jpg"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    for path in files[: max(0, len(files) - MAX_THUMBS)]:
        path.unlink(missing_ok=True)


def thumbnail(source: Path) -> Path | None:
    """A small JPEG of ``source``.

    The original when ffmpeg is missing or all slots are busy (it is a plain
    image file found by name, never a link); None when ffmpeg ran and could
    not read it, so a file that is not really an image is never handed out.
    """
    try:
        target = _thumb_path(source)
    except OSError:
        return None
    if target.is_file():
        return target
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not _slots.acquire(blocking=False):
        return source
    tmp = target.with_suffix(f".{threading.get_ident()}.tmp.jpg")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                ffmpeg,
                "-v",
                "error",
                "-y",
                "-protocol_whitelist",
                "file",
                "-f",
                "image2",
                "-pattern_type",
                "none",
                "-i",
                str(source),
                "-vf",
                f"scale={THUMB_WIDTH}:-2",
                "-q:v",
                "4",
                "-frames:v",
                "1",
                str(tmp),
            ],
            check=True,
            timeout=20,
            capture_output=True,
        )
        tmp.replace(target)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.info("Poster thumbnail failed for %s: %s", source, exc)
        tmp.unlink(missing_ok=True)
        return None
    finally:
        _slots.release()
    if int(target.stem[:2], 16) == 0:  # roughly every 256th new thumbnail
        threading.Thread(target=_prune, daemon=True).start()
    return target


def poster_for(folder_name: str, custom_path_id=None, lang_folder=None) -> Path | None:
    """Resolve a title folder safely inside its location and return its thumbnail."""
    base = library._resolve_base(custom_path_id, lang_folder)
    target = library._safe_child(base, folder_name)
    if target is None or not target.is_dir():
        return None
    source = find_poster(target)
    return thumbnail(source) if source else None
