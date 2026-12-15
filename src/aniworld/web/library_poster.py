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
_NAMES = ("poster", "folder", "cover")
_EXTS = (".jpg", ".jpeg", ".png", ".webp")
_lock = threading.Lock()


def find_poster(folder: Path) -> Path | None:
    """The title's poster file, or None. Plain names first, then ``*-poster``."""
    try:
        files = {p.name.lower(): p for p in folder.iterdir() if p.is_file()}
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
        f"{source}|{stat.st_size}|{stat.st_mtime_ns}".encode()
    ).hexdigest()
    return THUMB_DIR / key[:2] / f"{key}.jpg"


def thumbnail(source: Path) -> Path:
    """A small JPEG of ``source``; falls back to the original if ffmpeg fails."""
    try:
        target = _thumb_path(source)
    except OSError:
        return source
    if target.is_file():
        return target
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return source
    with _lock:
        if target.is_file():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(f".{threading.get_ident()}.tmp.jpg")
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-y",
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
            return source
    return target


def poster_for(folder_name: str, custom_path_id=None, lang_folder=None) -> Path | None:
    """Resolve a title folder safely inside its location and return its thumbnail."""
    base = library._resolve_base(custom_path_id, lang_folder)
    target = library._safe_child(base, folder_name)
    if target is None or not target.is_dir():
        return None
    source = find_poster(target)
    return thumbnail(source) if source else None
