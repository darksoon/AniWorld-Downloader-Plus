"""Broken and duplicate episode files in a library folder.

The completeness check knows which episodes are on disk; this module looks at
the files themselves. A file counts as broken when ffprobe cannot read it, when
it has no video or no audio track, or when it is far shorter than the other
episodes of its season (a download the hoster cut off). Two files for the same
season and episode are a duplicate (an old copy next to a new one).

Probes are cached per path, size and modification time, so only new or changed
files are read again. Nothing here deletes anything; the library's delete
action only removes files this module reported.
"""

import json
import os
import re
import shutil
import statistics
import subprocess
from pathlib import Path

from ..logger import get_logger
from . import db

logger = get_logger(__name__)

PROBE_TIMEOUT = 60
# Shorter than this share of the season's typical length is cut off
SHORT_SHARE = 0.6
# Seasons whose episodes are shorter than this are left alone (shorts, recaps)
MIN_TYPICAL_SECONDS = 300
# Others needed in the season before "shorter than usual" is trusted
MIN_PEERS = 3
# Two files of one episode only count as a duplicate when their lengths match
SAME_LENGTH_SHARE = 0.85
# Names that mark parts or language versions, not a second copy
_PART_RE = re.compile(r"(?i)\b(part|teil|cd|pt)[ ._-]?\d|\b(ger|eng|jap|dub|sub)\b")
# Probe results that say nothing about the file itself
_UNKNOWN = ("ffprobe missing", "probe timed out")
# The storage failing to deliver the file says nothing about the file
_IO_MARKS = (
    "input/output error",
    "permission denied",
    "stale file handle",
    "transport endpoint",
    "no such file",
    "resource temporarily unavailable",
)


def is_io_error(error):
    low = str(error or "").lower()
    return any(mark in low for mark in _IO_MARKS)


def enabled():
    return os.environ.get("ANIWORLD_CHECK_FILE_HEALTH", "1").strip() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _run_probe(path):
    """(duration, has_video, has_audio, error) straight from ffprobe."""
    try:
        done = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT,
            check=False,
        )
    except FileNotFoundError:
        return None, False, False, "ffprobe missing"
    except subprocess.TimeoutExpired:
        return None, False, False, "probe timed out"
    if done.returncode != 0:
        return None, False, False, (done.stderr or "").strip()[:200] or "unreadable"
    try:
        data = json.loads(done.stdout or "{}")
    except ValueError:
        return None, False, False, "unreadable"
    kinds = {stream.get("codec_type") for stream in data.get("streams") or []}
    try:
        duration = float((data.get("format") or {}).get("duration"))
    except (TypeError, ValueError):
        duration = None
    return duration, "video" in kinds, "audio" in kinds, None


def _storage_reads(path, size, chunk=1024 * 1024):
    """Whether the storage hands out both ends of the file."""
    try:
        with open(path, "rb") as handle:
            first = handle.read(chunk)
            handle.seek(max(0, size - chunk))
            last = handle.read(chunk)
    except OSError:
        return False
    return len(first) == len(last) == min(size, chunk)


def available():
    return shutil.which("ffprobe") is not None


def probe(path, cached_only=False, fresh=False):
    """Probe of one file: dict with duration, has_video, has_audio, error.

    Only clean results are cached (by path, size and mtime): a read error may be
    a passing storage hiccup and is probed again next time. ``cached_only``
    returns None instead of running ffprobe; ``fresh`` skips the cache.
    """
    path = Path(path)
    try:
        info = path.stat()
    except OSError as exc:
        return {"duration": None, "has_video": 0, "has_audio": 0, "error": str(exc)}
    cached = None
    if not fresh:
        try:
            cached = db.file_health_cached(path, info.st_size, info.st_mtime)
        except Exception:  # pragma: no cover - the cache is only a shortcut
            cached = None
    if cached is not None:
        return cached
    if cached_only:
        return None
    duration, has_video, has_audio, error = _run_probe(path)
    if is_io_error(error) and _storage_reads(path, info.st_size):
        error = "damaged"  # ffprobe says the same about a file that ends early
    result = {
        "duration": duration,
        "has_video": int(has_video),
        "has_audio": int(has_audio),
        "error": error,
    }
    if error is None:
        try:
            db.file_health_store(
                path, info.st_size, info.st_mtime, duration, has_video, has_audio, error
            )
        except Exception:  # pragma: no cover - cache write is best-effort
            logger.debug("filehealth: could not cache %s", path)
    return result


def _label(key):
    season, episode = key
    return f"S{season:02d}E{episode:02d}"


def _reason(result):
    if result.get("error") in _UNKNOWN or is_io_error(result.get("error")):
        return None  # nothing known about the file: never call it broken
    if result.get("error"):
        return "unreadable"
    if not result.get("has_video"):
        return "no-video"
    if not result.get("has_audio"):
        return "no-audio"
    return None


def _stamp(path):
    try:
        info = path.stat()
        return info.st_size, info.st_mtime
    except OSError:
        return 0, 0


def _same_length(a, b):
    if not a or not b:
        return True  # unknown length: the names decide
    return min(a, b) / max(a, b) >= SAME_LENGTH_SHARE


def folder_problems(folder, files_by_key, cached_only=False):
    """Broken files and duplicates among ``files_by_key`` ({(s, e): [paths]}).

    Returns a list of dicts, each naming files relative to ``folder``:
    ``{"kind": "broken", "episode", "file", "reason", "size", "duration"}`` and
    ``{"kind": "duplicate", "episode", "files": [{"file", "size", "duration"}]}``.
    """
    folder = Path(folder)
    if not cached_only and not available():
        return []
    probes = {}
    for files in files_by_key.values():
        for path in files:
            result = probe(path, cached_only=cached_only)
            if result is not None:
                probes[path] = result
    files_by_key = {
        key: [path for path in files if path in probes]
        for key, files in files_by_key.items()
    }

    def rel(path):
        try:
            return str(Path(path).relative_to(folder))
        except ValueError:
            return Path(path).name

    # A double episode file sits under each of its numbers: judge it once and
    # leave it out of the typical length, it is twice as long by design.
    keys_of = {}
    for key, files in files_by_key.items():
        for path in files:
            keys_of.setdefault(path, set()).add(key)
    multi = {path for path, keys in keys_of.items() if len(keys) > 1}
    judged = set()

    # Typical length per season, from every readable file but each one's own
    by_season = {}
    for (season, _episode), files in files_by_key.items():
        for path in files:
            if path in multi:
                continue
            duration = probes[path].get("duration")
            if duration and not _reason(probes[path]):
                by_season.setdefault(season, []).append((path, duration))

    problems = []
    for key in sorted(files_by_key):
        files = files_by_key[key]
        for path in files:
            if path in judged:
                continue
            judged.add(path)
            result = probes[path]
            reason = _reason(result)
            if reason is None and key[0] != 0:
                peers = [d for p, d in by_season.get(key[0], []) if p != path]
                duration = result.get("duration")
                if duration and len(peers) >= MIN_PEERS:
                    # a file holding n episodes should be about n times as long
                    typical = statistics.median(peers) * len(keys_of[path])
                    if (
                        typical >= MIN_TYPICAL_SECONDS
                        and duration < typical * SHORT_SHARE
                    ):
                        reason = "short"
            if reason:
                size, mtime = _stamp(path)
                problems.append(
                    {
                        "kind": "broken",
                        "episode": _label(key),
                        "file": rel(path),
                        "reason": reason,
                        "size": size,
                        "mtime": mtime,
                        "duration": result.get("duration"),
                    }
                )
        # Only copies of exactly the same episodes are duplicates: a double
        # episode next to a single one is not, and deleting it would lose one.
        by_keys = {}
        for path in files:
            by_keys.setdefault(frozenset(keys_of[path]), []).append(path)
        for covered, group in by_keys.items():
            if len(group) < 2 or min(covered) != key:
                continue  # a double file's group is reported at its first number
            durations = [probes[path].get("duration") for path in group]
            if not any(_PART_RE.search(path.name) for path in group) and all(
                _same_length(durations[0], d) for d in durations[1:]
            ):
                problems.append(
                    {
                        "kind": "duplicate",
                        "episode": "+".join(_label(k) for k in sorted(covered)),
                        "files": [
                            {
                                "file": rel(path),
                                "size": _stamp(path)[0],
                                "mtime": _stamp(path)[1],
                                "duration": probes[path].get("duration"),
                            }
                            for path in sorted(group, key=lambda p: p.name)
                        ],
                    }
                )
    return problems


def reported_files(problems):
    """Every file a problem list names, relative to its folder."""
    names = set()
    for problem in problems or []:
        if problem.get("kind") == "broken":
            names.add(problem.get("file"))
        for item in problem.get("files") or []:
            names.add(item.get("file"))
    names.discard(None)
    return names


def find_reported(problems, name):
    """(problem, item) for the file ``name`` in a problem list, or (None, None)."""
    for problem in problems or []:
        if problem.get("kind") == "broken" and problem.get("file") == name:
            return problem, problem
        for item in problem.get("files") or []:
            if item.get("file") == name:
                return problem, item
    return None, None


def still_broken(path):
    """Fresh probe right before a delete: whether the file is still bad."""
    return _reason(probe(path, fresh=True)) is not None
