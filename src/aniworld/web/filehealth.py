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
        return None, False, False, (done.stderr or "unreadable").strip()[:200]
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


def probe(path):
    """Cached probe of one file: dict with duration, has_video, has_audio, error."""
    path = Path(path)
    try:
        info = path.stat()
    except OSError as exc:
        return {"duration": None, "has_video": 0, "has_audio": 0, "error": str(exc)}
    try:
        cached = db.file_health_cached(path, info.st_size, info.st_mtime)
    except Exception:  # pragma: no cover - the cache is only a shortcut
        cached = None
    if cached is not None:
        return cached
    duration, has_video, has_audio, error = _run_probe(path)
    result = {
        "duration": duration,
        "has_video": int(has_video),
        "has_audio": int(has_audio),
        "error": error,
    }
    if error not in ("ffprobe missing", "probe timed out"):  # worth another try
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


def _size(path):
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _reason(result):
    if result.get("error"):
        return "unreadable"
    if not result.get("has_video"):
        return "no-video"
    if not result.get("has_audio"):
        return "no-audio"
    return None


def folder_problems(folder, files_by_key):
    """Broken files and duplicates among ``files_by_key`` ({(s, e): [paths]}).

    Returns a list of dicts, each naming files relative to ``folder``:
    ``{"kind": "broken", "episode", "file", "reason", "size", "duration"}`` and
    ``{"kind": "duplicate", "episode", "files": [{"file", "size", "duration"}]}``.
    """
    folder = Path(folder)
    probes = {}
    for files in files_by_key.values():
        for path in files:
            probes[path] = probe(path)

    def rel(path):
        try:
            return str(Path(path).relative_to(folder))
        except ValueError:
            return Path(path).name

    # Typical length per season, from every readable file but each one's own
    by_season = {}
    for (season, _episode), files in files_by_key.items():
        for path in files:
            duration = probes[path].get("duration")
            if duration and not _reason(probes[path]):
                by_season.setdefault(season, []).append((path, duration))

    problems = []
    for key in sorted(files_by_key):
        files = files_by_key[key]
        for path in files:
            result = probes[path]
            reason = _reason(result)
            if reason is None and key[0] != 0:
                peers = [d for p, d in by_season.get(key[0], []) if p != path]
                duration = result.get("duration") or 0
                if len(peers) >= MIN_PEERS:
                    typical = statistics.median(peers)
                    if (
                        typical >= MIN_TYPICAL_SECONDS
                        and duration < typical * SHORT_SHARE
                    ):
                        reason = "short"
            if reason:
                problems.append(
                    {
                        "kind": "broken",
                        "episode": _label(key),
                        "file": rel(path),
                        "reason": reason,
                        "size": _size(path),
                        "duration": result.get("duration"),
                    }
                )
        if len(files) > 1:
            problems.append(
                {
                    "kind": "duplicate",
                    "episode": _label(key),
                    "files": [
                        {
                            "file": rel(path),
                            "size": _size(path),
                            "duration": probes[path].get("duration"),
                        }
                        for path in sorted(files, key=lambda p: p.name)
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
