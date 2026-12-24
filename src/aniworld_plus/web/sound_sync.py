"""Files whose audio tracks do not run in time with each other.

A second language that was added to an episode may start a little late. The
languages share music and noises, so comparing them shows how far one is off
(``models/common/align.py``). A steady shift can be corrected by moving the
track: nothing is encoded again, and it can be taken back.

Which of the two tracks fits the picture cannot be heard from the sound, so
the first one is only a suggestion and nothing changes without a button press.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..logger import get_logger
from ..models.common import align
from . import audio_tags as tags
from . import db

logger = get_logger(__name__)

NOTICED = 0.15  # seconds from which lips and voice are visibly apart
EXACT = 0.06  # how closely a moved track has to end up where it should
READERS = 2
LOST_AT_MOST = 0.5  # seconds of sound at the very start a track may lose
SILENT = -45  # dB, the loudest a start may be that counts as silent
APART = "apart"  # cut differently: the shift changes within the file

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_sound_sync (
    path TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    seconds REAL NOT NULL,
    tracks TEXT NOT NULL,
    late TEXT NOT NULL,
    moved TEXT NOT NULL DEFAULT '{}',
    moved_at TEXT,
    error TEXT
)
"""

ERRORS = (
    *tags.ERRORS,
    "Only MKV files can be changed, and MKVToolNix has to be installed",
    "The moved track did not end up in time",
    "The start of the track would be cut off",
)

_lock = threading.Lock()
_stop = threading.Event()
_state = {"phase": "", "done": 0, "total": 0, "last_run": None, "note": ""}


def is_running():
    return _lock.locked()


def _start(target, *args):
    """Run one job at a time in the background; False when one is running."""
    if not _lock.acquire(blocking=False):
        return False
    _stop.clear()
    _state.update(phase="", done=0, total=0, note="")

    def run():
        try:
            target(*args)
        except Exception:
            logger.exception("sound sync: the job failed")
            _state["note"] = "failed"
        finally:
            _state["phase"] = ""
            _lock.release()

    try:
        threading.Thread(target=run, name="aniworld-sound-sync", daemon=True).start()
    except RuntimeError:  # no thread to be had
        _lock.release()
        return False
    return True


def start_check():
    return _start(_check)


def stop():
    _stop.set()


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------
def _known(table, *columns):
    """{path: row} of one of the two tables, for files that did not change."""
    with db.session() as conn:
        conn.execute(_SCHEMA)
        conn.execute(tags._SCHEMA)
        rows = conn.execute(
            f"SELECT path, size, mtime, {', '.join(columns)} FROM {table}"
        )  # fixed names only
        return {row["path"]: dict(row) for row in rows}


def _unchanged(row, info):
    return (
        row is not None
        and row["size"] == info.st_size
        and abs(row["mtime"] - info.st_mtime) < 1
    )


def _check():
    if not align.available():
        _state["note"] = "numpy"
        return
    files = tags._library_files()
    done = _known("homelab_sound_sync", "late")
    probed = _known("homelab_audio_tags", "tracks", "seconds")
    _state.update(phase="read", total=len(files))

    def look(item):
        """The file with its tracks when it has to be compared."""
        path, title = item
        _state["done"] += 1
        if _stop.is_set():
            return None
        try:
            info = path.stat()
        except OSError:
            return None
        if _unchanged(done.get(str(path)), info):
            return None
        held = probed.get(str(path))
        if _unchanged(held, info):
            languages, seconds = json.loads(held["tracks"]), held["seconds"]
        else:
            languages, seconds = tags._probe(path) or ([], 0)
        return (path, title, info, languages, seconds) if len(languages) > 1 else None

    with ThreadPoolExecutor(tags.READERS) as pool:
        work = [found for found in pool.map(look, sorted(files.items())) if found]
    if _stop.is_set():
        return
    _state.update(phase="compare", done=0, total=len(work))

    def compare(found):
        path, title, info, languages, seconds = found
        late = {}
        for track in range(1, len(languages)):
            if _stop.is_set():
                return
            late[str(track)] = _lateness(path, track, seconds)
        _remember(path, title, info, languages, seconds, late)
        _state["done"] += 1

    with ThreadPoolExecutor(READERS) as pool:
        list(pool.map(compare, work))
    if _stop.is_set():
        return
    _forget(path for path in done if Path(path) not in files)
    _state["last_run"] = tags._now()


def _lateness(path, track, seconds):
    """Seconds a track is late, ``APART``, or None when it cannot be told."""
    fit = align.measure_tracks(path, track, seconds)
    if fit.same_cut is None:
        return None
    return fit.offset if fit.same_cut else APART


def _remember(path, title, info, languages, seconds, late):
    """Store a result. A correction made here can still be taken back when only
    something else about the file changed, such as its language tags."""
    with db.session() as conn:
        old = conn.execute(
            "SELECT * FROM homelab_sound_sync WHERE path = ?", (str(path),)
        ).fetchone()
        keep = (
            old is not None
            and len(json.loads(old["tracks"])) == len(languages)
            and abs(old["seconds"] - seconds) < 0.01
            and _alike(json.loads(old["late"]), late)
        )
        conn.execute(
            "INSERT OR REPLACE INTO homelab_sound_sync"
            " (path, title, size, mtime, seconds, tracks, late, moved, moved_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(path),
                str(title),
                info.st_size,
                info.st_mtime,
                seconds,
                json.dumps(languages),
                json.dumps(late),
                old["moved"] if keep else "{}",
                old["moved_at"] if keep else None,
            ),
        )


def _alike(before, now):
    """Whether two measurements of the tracks say the same."""

    def same(a, b):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) <= EXACT
        return a == b

    return before.keys() == now.keys() and all(same(before[k], now[k]) for k in now)


def _forget(missing):
    from . import paths

    bases = [Path(base) for base in paths.scan_bases()]
    gone = [
        (path,)
        for path in missing
        if not Path(path).exists()
        # A library that is not mounted must not cost its records
        and any(Path(path).is_relative_to(b) and tags._filled(b) for b in bases)
    ]
    with db.session() as conn:
        conn.executemany("DELETE FROM homelab_sound_sync WHERE path = ?", gone)


# ---------------------------------------------------------------------------
# Moving tracks
# ---------------------------------------------------------------------------
def _off(late):
    """{track: seconds} of the tracks one would notice."""
    return {
        track: value
        for track, value in late.items()
        if isinstance(value, (int, float)) and abs(value) >= NOTICED
    }


def _plan(row, first):
    """{track: seconds to move it}, empty when there is nothing to do.

    ``first``: the first track is the wrong one. It moves then, together with
    those that agree with it.
    """
    late = json.loads(row["late"])
    off = _off(late)
    if not off:
        return {}
    if not first:
        return {track: -value for track, value in off.items()}
    if not _can_move_first(late):
        return {}
    others = ["0", *(track for track in late if track not in off)]
    return dict.fromkeys(others, sum(off.values()) / len(off))


def _can_move_first(late):
    """Only when all that differ do so alike, and nothing is in doubt."""
    off = list(_off(late).values())
    return (
        bool(off)
        and max(off) - min(off) <= EXACT
        and all(isinstance(value, (int, float)) for value in late.values())
    )


def apply(titles):
    """Correct titles in the background: ``{title: move the first track?}``."""
    return _start(_apply, dict(titles))


def undo(titles):
    return _start(_undo, set(titles))


def _rows(titles):
    with db.session() as conn:
        conn.execute(_SCHEMA)
        rows = conn.execute("SELECT * FROM homelab_sound_sync ORDER BY path").fetchall()
    return [dict(row) for row in rows if row["title"] in titles]


def _apply(titles):
    work = [(row, _plan(row, titles[row["title"]])) for row in _rows(titles)]
    _change("move", [(row, plan) for row, plan in work if plan])


def _undo(titles):
    work = [(row, json.loads(row["moved"])) for row in _rows(titles)]
    _change(
        "undo", [(r, {t: -s for t, s in moved.items()}) for r, moved in work if moved]
    )


def _change(phase, work):
    _state.update(phase=phase, done=0, total=len(work))
    for row, moves in work:
        if _stop.is_set():
            return
        try:
            _move(row, moves)
        except tags.TagError as exc:
            _save(row["path"], error=str(exc))
            logger.info("sound sync: %s: %s", row["path"], exc)
        except OSError as exc:
            _save(row["path"], error=ERRORS[4])
            logger.warning("sound sync: %s: %s", row["path"], exc)
        _state["done"] += 1


def can_write(path):
    return Path(path).suffix.lower() == ".mkv" and bool(shutil.which("mkvmerge"))


def _track_ids(path):
    """mkvmerge's number of every track, and of the audio tracks alone."""
    try:
        done = tags._call(["mkvmerge", "-J", str(path)], tags.PROBE_TIMEOUT)
        found = json.loads(done.stdout or "{}").get("tracks") or []
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise tags.TagError(ERRORS[4]) from exc
    audio = [track["id"] for track in found if track["type"] == "audio"]
    return [track["id"] for track in found], audio


def _start_is_silent(path, track, seconds):
    """Whether nothing can be heard in the first seconds of a track."""
    try:
        done = subprocess.run(
            [
                *("ffmpeg", "-hide_banner", "-nostdin", "-i", str(path)),
                *("-map", f"0:a:{track}", "-t", f"{seconds:.3f}"),
                *("-af", "volumedetect", "-f", "null", "-"),
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=tags.PROBE_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise tags.TagError(ERRORS[4]) from exc
    if done.returncode:
        raise tags.TagError(ERRORS[4])
    loudest = re.search(r"max_volume: (-?[\d.]+|-inf) dB", done.stderr or "")
    # No figure at all: the track only starts later, there is nothing to lose
    return loudest is None or float(loudest.group(1)) <= SILENT


def _move(row, moves):
    if not can_write(row["path"]):
        raise tags.TagError(ERRORS[6])
    path, info = tags._guard({**row, "written_at": row["moved_at"]})
    languages, late = json.loads(row["tracks"]), json.loads(row["late"])
    order, audio = _track_ids(path)
    if len(audio) != len(languages):
        raise tags.TagError(ERRORS[0])
    # What is moved ahead of the start is gone for good, taking the move back
    # would only bring silence
    for track, seconds in moves.items():
        cut = -seconds - 0.15  # the encoder lets sound ring a little early
        if cut > LOST_AT_MOST and not _start_is_silent(path, int(track), cut):
            raise tags.TagError(ERRORS[8])
    # Where every track has to be afterwards, measured against the first one
    ahead = moves.get("0", 0)
    wanted = {
        track: value + moves.get(track, 0) - ahead
        for track, value in late.items()
        if isinstance(value, (int, float))
    }
    found = {}

    def in_time(fresh):
        for track, value in wanted.items():
            now = _lateness(fresh, int(track), row["seconds"])
            if not isinstance(now, (int, float)) or abs(now - value) > EXACT:
                logger.warning("sound sync: %s: %s is at %s", path, track, now)
                raise tags.TagError(ERRORS[7])
            found[track] = now
        return True

    sync = []
    for track, seconds in moves.items():
        sync += ["--sync", f"{audio[int(track)]}:{round(seconds * 1000)}"]
    keep_order = ["--track-order", ",".join(f"0:{number}" for number in order)]
    tags.replace_by_copy(
        path,
        info,
        lambda fresh: ["mkvmerge", "-o", str(fresh), *keep_order, *sync, str(path)],
        good=(0, 1),  # 1 is a warning
        proof=in_time,
        drift=max(map(abs, moves.values())),
    )
    moved = json.loads(row["moved"])
    for track, seconds in moves.items():
        moved[track] = round(moved.get(track, 0) + seconds, 3)
    moved = {track: seconds for track, seconds in moved.items() if seconds}
    info = path.stat()
    _save(
        str(path),
        size=info.st_size,
        mtime=info.st_mtime,
        late=json.dumps({**late, **found}),
        moved=json.dumps(moved),
        moved_at=tags._now() if moved else None,
        error=None,
    )


def _save(path, **values):
    fields = ", ".join(f"{name} = ?" for name in values)  # names from this file only
    with db.session() as conn:
        conn.execute(
            f"UPDATE homelab_sound_sync SET {fields} WHERE path = ?",
            (*values.values(), path),
        )


# ---------------------------------------------------------------------------
# For the page
# ---------------------------------------------------------------------------
def report():
    """Titles with a track that is off, and those that were corrected here."""
    with db.session() as conn:
        conn.execute(_SCHEMA)
        rows = conn.execute("SELECT * FROM homelab_sound_sync ORDER BY path").fetchall()
    late_titles, done_titles, unknown = {}, {}, 0
    for row in rows:
        late, tracks = json.loads(row["late"]), json.loads(row["tracks"])
        off, moved = _off(late), json.loads(row["moved"])
        apart = [track for track, value in late.items() if value == APART]
        unknown += None in late.values()
        if off or apart:
            entry = late_titles.setdefault(row["title"], _entry(row, tracks))
            entry["files"] += 1
            entry["apart"] += bool(apart)
            entry["fixable"] += bool(off) and can_write(row["path"])
            entry["first"] &= not off or _can_move_first(late)
            _count(entry, tracks, off)
            if row["error"]:
                entry["errors"][row["error"]] = entry["errors"].get(row["error"], 0) + 1
        if moved:
            entry = done_titles.setdefault(row["title"], _entry(row, tracks))
            entry["files"] += 1
            entry["at"] = max(entry["at"] or "", row["moved_at"] or "")
            _count(entry, tracks, moved)
    return {
        "titles": list(late_titles.values()),
        "moved": list(done_titles.values()),
        "checked": len(rows),
        "unknown": unknown,
        "running": is_running(),
        **_state,
    }


def _count(entry, tracks, shifts):
    """Collect the smallest and the largest shift of each language."""
    for track, seconds in shifts.items():
        code = tracks[int(track)]
        low, high = entry["shifts"].get(code, (seconds, seconds))
        entry["shifts"][code] = (min(low, seconds), max(high, seconds))


def _entry(row, tracks):
    title = Path(row["title"])
    return {
        "key": row["title"],
        "title": title.stem if row["title"] == row["path"] else title.name,
        "path": row["path"],
        "against": tracks[0],
        "files": 0,
        "shifts": {},
        "apart": 0,  # files cut differently, which moving cannot mend
        "fixable": 0,
        "first": True,  # whether the first track may be the one to move
        "errors": {},
        "at": None,
    }
