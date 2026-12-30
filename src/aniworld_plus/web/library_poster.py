"""Poster thumbnails for the library grid.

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
    if source:
        return thumbnail(source)
    return online_poster(folder_name, custom_path_id)


# ---------------------------------------------------------------------------
# No poster file in the folder, use the one of the matched series
# ---------------------------------------------------------------------------
ONLINE_DIR = THUMB_DIR / "online"
_online_slots = threading.BoundedSemaphore(2)
_RETRY_SECONDS = 24 * 3600


def _series_url_of(folder_name, custom_path_id):
    try:
        from .autosync import _folder_series_url

        return _folder_series_url(folder_name, custom_path_id)[0]
    except Exception:  # pragma: no cover - no match, no poster
        return None


def online_poster(folder_name, custom_path_id=None):
    """The matched series' poster from the site, downloaded once and kept."""
    import time

    url = _series_url_of(folder_name, custom_path_id)
    if not url:
        return None
    key = hashlib.sha1(url.encode("utf-8"), usedforsecurity=False).hexdigest()
    ONLINE_DIR.mkdir(parents=True, exist_ok=True)
    target = ONLINE_DIR / f"{key}.jpg"
    miss = ONLINE_DIR / f"{key}.none"
    if target.is_file() and target.stat().st_size:
        return thumbnail(target)
    if miss.is_file() and time.time() - miss.stat().st_mtime < _RETRY_SECONDS:
        return None
    # never hold the request: the download runs in the background and the
    # poster shows up on the next visit
    with _pending_lock:
        if key in _pending:
            return None
        _pending.add(key)
    _jobs.put((folder_name, url, target, miss, key))
    _ensure_worker()
    return None


_pending = set()
_pending_lock = threading.Lock()
_jobs = __import__("queue").Queue()
_worker = None


def _ensure_worker():
    """One background worker fetches the posters one by one, at its own pace,
    so a big grid never starts hundreds of threads or slows down a check."""
    global _worker
    with _pending_lock:
        if _worker is not None and _worker.is_alive():
            return
        _worker = threading.Thread(target=_work, name="aniworld-posters", daemon=True)
        _worker.start()


def _work():
    import time

    while True:
        job = _jobs.get()
        try:
            _fetch_online(*job)
        except Exception:
            logger.debug("online poster failed", exc_info=True)
        time.sleep(1.0)


def _fetch_online(folder_name, url, target, miss, key):
    from ..models.common.http import get_public

    _online_slots.acquire()
    try:
        if target.is_file() and target.stat().st_size:  # another request was faster
            return target
        from ..providers import resolve_provider

        series = resolve_provider(url).series_cls(url=url)
        image = getattr(series, "poster_url", "") or ""
        if not image.startswith("http"):
            miss.touch()
            return None
        # The address comes from the site, it must not lead into the own network
        response = get_public(image, timeout=20)
        response.raise_for_status()
        data = response.content or b""
        if not 500 <= len(data) <= 5 * 1024 * 1024:
            miss.touch()
            return None
        tmp = target.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(target)
        small = thumbnail(target)
        if small is None:  # not an image after all
            target.unlink(missing_ok=True)
            miss.touch()
            return None
        return small
    except Exception as exc:
        logger.debug("online poster for %s failed: %s", folder_name, exc)
        miss.touch()
        return None
    finally:
        _online_slots.release()
        with _pending_lock:
            _pending.discard(key)
