"""Per-episode download history and a small statistics view.

Every episode attempt of the queue worker leaves one row: which hoster served
it, in which language, how big the file came out and how long it took. A
failed first try is kept as ``retry`` so hoster failure rates stay honest even
when the second try at the end of the item works.

Kept in its own table, created on first use, so upstream migrations never
collide with it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, timedelta
from pathlib import Path
from statistics import median
from urllib.parse import unquote, urlencode, urlsplit

from ..logger import get_logger
from . import db

logger = get_logger(__name__)

STATUSES = ("ok", "present", "retry", "failed")
_ready = None  # the database path the table was created in
_ready_lock = threading.Lock()

_TABLE = """
CREATE TABLE IF NOT EXISTS homelab_download_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    queue_id INTEGER,
    title TEXT NOT NULL DEFAULT '',
    series_url TEXT NOT NULL DEFAULT '',
    episode_url TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    hoster TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    error TEXT,
    path TEXT,
    size INTEGER,
    seconds REAL,
    finished_at TEXT NOT NULL DEFAULT (datetime('now'))
)
"""
_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_hist_finished ON homelab_download_history (finished_at)",
    "CREATE INDEX IF NOT EXISTS idx_hist_episode ON homelab_download_history (episode_url)",
    "CREATE INDEX IF NOT EXISTS idx_hist_queue ON homelab_download_history (queue_id)",
)


# Columns added later. Older tables get them via ALTER on first use.
# codec/height: the first video stream as ffprobe saw it; probed_mtime: the
# file's mtime at that probe, so a file the HEVC conversion rewrote later is
# probed again. codec '' means "probed, nothing readable".
_MIGRATIONS = {
    "codec": "TEXT",
    "height": "INTEGER",
    "probed_mtime": "REAL",
}


def _migrate(conn):
    existing = {
        r["name"] for r in conn.execute("PRAGMA table_info(homelab_download_history)")
    }
    for column, spec in _MIGRATIONS.items():
        if column not in existing:
            conn.execute(
                f"ALTER TABLE homelab_download_history ADD COLUMN {column} {spec}"
            )


def _ensure():
    global _ready
    target = str(db.DB_PATH)
    if _ready == target:
        return
    with _ready_lock:
        if _ready == target:
            return
        with db.session() as conn:
            conn.execute(_TABLE)
            _migrate(conn)
            for statement in _INDEXES:
                conn.execute(statement)
        _ready = target


# ---------------------------------------------------------------------------
# Video format (codec and height) of the downloaded file
# ---------------------------------------------------------------------------
# Short on purpose: a probe must never hold up a download or the page
PROBE_TIMEOUT = 8
# Lazy fill per history request: at most this many probes, in this many seconds
FILL_LIMIT = 10
FILL_BUDGET = 6.0
_fill_lock = threading.Lock()
_pool = None
_pool_lock = threading.Lock()
_CODEC_NAMES = {
    "hevc": "HEVC",
    "h265": "HEVC",
    "h264": "H.264",
    "av1": "AV1",
    "vp9": "VP9",
    "vp8": "VP8",
    "mpeg4": "MPEG-4",
    "mpeg2video": "MPEG-2",
    "msmpeg4v3": "DivX",
}


def parse_probe(text):
    """``(codec, height)`` of the first real video stream in ffprobe JSON.

    Cover pictures (``attached_pic``) do not count. ``('', None)`` when there
    is no video stream, None when the output is not JSON at all.
    """
    try:
        data = json.loads(text or "")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    for stream in data.get("streams") or ():
        if not isinstance(stream, dict):
            continue
        if stream.get("codec_type", "video") != "video":
            continue
        if (stream.get("disposition") or {}).get("attached_pic"):
            continue
        codec = str(stream.get("codec_name") or "").strip().lower()
        try:
            height = int(stream.get("height") or 0) or None
        except (TypeError, ValueError):
            height = None
        if codec:
            return codec, height
    return "", None


def format_label(codec, height):
    """``HEVC (1080p)``, ``H.264`` or None when nothing is known."""
    if not codec:
        return None
    name = _CODEC_NAMES.get(str(codec).lower(), str(codec).upper())
    return f"{name} ({int(height)}p)" if height else name


def probe_format(path, timeout=PROBE_TIMEOUT):
    """``(codec, height)`` of one file, None when the probe said nothing.

    None (not stored, tried again later) for a missing ffprobe, a timeout or a
    file that is not there; ``('', None)`` for a file ffprobe could not read.
    """
    try:
        done = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v",
                "-show_entries",
                "stream=codec_type,codec_name,height:stream_disposition=attached_pic",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        if "No such file" in (done.stderr or ""):
            return None
        return "", None
    return parse_probe(done.stdout) or ("", None)


def _store_format(path_text, codec, height, mtime):
    with db.session() as conn:
        conn.execute(
            "UPDATE homelab_download_history SET codec = ?, height = ?,"
            " probed_mtime = ? WHERE path = ?",
            (codec, height, mtime, path_text),
        )


def probe_and_store(path_text, db_path=None):
    """Probe one file and store the result on every row with that path.

    ``db_path``: the database the row was written to; when the app has moved
    on to another one meanwhile (tests), the result is dropped.
    """
    try:
        mtime = os.path.getmtime(path_text)
    except OSError:
        return None
    found = probe_format(path_text)
    if found is None:
        return None
    if db_path is not None and str(db.DB_PATH) != db_path:
        return None
    try:
        _store_format(path_text, found[0], found[1], mtime)
    except Exception as exc:
        logger.debug("Download history: format not stored: %s", exc)
    return {"codec": found[0], "height": found[1], "probed_mtime": mtime}


def _schedule_probe(path_text):
    """Probe a fresh download off the worker thread: one at a time, in order."""
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hist-probe")
    _pool.submit(probe_and_store, path_text, str(db.DB_PATH))


def _needs_probe(row):
    """The current mtime when this row's file wants a (new) probe, else None."""
    path_text = row.get("path")
    if not path_text or row.get("status") not in ("ok", "present"):
        return None
    try:
        mtime = os.path.getmtime(path_text)
    except (OSError, TypeError, ValueError):
        return None  # gone or unreachable: keep what was stored
    if row.get("codec") is None or row.get("probed_mtime") is None:
        return mtime
    if abs(float(row["probed_mtime"]) - mtime) > 1:
        return mtime  # rewritten since (the HEVC conversion), probe again
    return None


def fill_formats(rows, limit=FILL_LIMIT, budget=FILL_BUDGET):
    """Probe up to ``limit`` rows without a (current) format, in place.

    Old rows and files changed since their probe are filled lazily while the
    list is looked at. Capped by count and time and only one request at a time,
    so the list never waits long; the rest follows on the next request.
    Returns the number of probes run.
    """
    if not rows or not _fill_lock.acquire(blocking=False):
        return 0
    probes = 0
    started = time.monotonic()
    done = {}
    try:
        for row in rows:
            path_text = row.get("path")
            if path_text in done:
                if done[path_text]:
                    row.update(done[path_text])
                continue
            # at least one probe per request, so the fill always moves on
            if probes >= limit or (probes and time.monotonic() - started > budget):
                break
            if _needs_probe(row) is None:
                continue
            probes += 1
            found = probe_and_store(path_text)
            done[path_text] = found
            if found:
                row.update(found)
    finally:
        _fill_lock.release()
    return probes


def episode_label(url: str) -> str:
    """S01E05, Film 2 or the last URL segment."""
    m = re.search(r"staffel[-=](\d+)(?:/episode-|&folge=)(\d+)", url or "")
    if m:
        return f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}"
    m = re.search(r"/filme?/film-(\d+)", url or "")
    if m:
        return f"Film {m.group(1)}"
    m = re.search(r"[#&]titel=([^&]+)", url or "")
    if m:
        return unquote(m.group(1))
    return (url or "?").rstrip("/").rsplit("/", 1)[-1]


def record(
    *,
    queue_id,
    item,
    episode_url,
    status,
    hoster="",
    error=None,
    path=None,
    seconds=None,
):
    """Store one attempt. Never raises: history must not break a download."""
    if status not in STATUSES:
        return
    try:
        _ensure()
        size = None
        path_text = None
        if path:
            path_text = str(path)
            try:
                size = os.path.getsize(path_text)
            except OSError:
                size = None
        with db.session() as conn:
            conn.execute(
                "INSERT INTO homelab_download_history (queue_id, title, series_url,"
                " episode_url, label, language, hoster, source, status, error, path,"
                " size, seconds) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    queue_id,
                    str(item.get("title") or ""),
                    str(item.get("series_url") or ""),
                    str(episode_url or ""),
                    episode_label(episode_url),
                    str(item.get("language") or ""),
                    str(hoster or ""),
                    str(item.get("source") or ""),
                    status,
                    (str(error)[:500] if error else None),
                    path_text,
                    size,
                    (round(float(seconds), 1) if seconds is not None else None),
                ),
            )
    except Exception as exc:
        logger.warning("Download history not written: %s", exc)
        return
    if path_text and status == "ok":
        # The format column; in the background, a slow share must
        # not hold up the next episode
        try:
            _schedule_probe(path_text)
        except Exception as exc:
            logger.debug("Download history: format probe not started: %s", exc)


def usual_size(series_url):
    """Bytes an episode usually has: of this series, else of its site, or None."""
    from ..providers import normalize_url

    _ensure()
    host = urlsplit(series_url).hostname or ""
    with db.session() as conn:
        for where, value, enough in (
            ("series_url = ?", normalize_url(series_url), 1),
            ("series_url LIKE ?", f"%://{host}/%" if host else "", 5),
        ):
            sizes = [
                row[0]
                for row in conn.execute(
                    "SELECT size FROM homelab_download_history"
                    f" WHERE status = 'ok' AND size > 0 AND {where}"
                    " ORDER BY id DESC LIMIT 60",
                    (value,),
                )
            ]
            if len(sizes) >= enough:
                return int(median(sizes))
    return None


def last_saved(folder):
    """When a download was last saved below this folder (Unix time), or None."""
    _ensure()
    start = str(folder).rstrip("/\\") + os.sep
    with db.session() as conn:
        row = conn.execute(
            "SELECT CAST(strftime('%s', MAX(finished_at)) AS INTEGER)"
            " FROM homelab_download_history"
            " WHERE status = 'ok' AND substr(path, 1, ?) = ?",
            (len(start), start),
        ).fetchone()
    return row[0]


def file_status(path, started_wall):
    """``present`` when the file was already there before this attempt."""
    try:
        mtime = os.path.getmtime(str(path))
    except (OSError, TypeError):
        return "ok"
    # A generous margin: the pool sits on a network share whose clock can lag
    # behind ours, a fresh download must never count as "already there"
    return "present" if mtime < started_wall - 120 else "ok"


def recent(*, limit=50, offset=0, search="", status="", series_url=""):
    _ensure()
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    where, params = [], []
    if status in STATUSES:
        where.append("status = ?")
        params.append(status)
    if search:
        where.append("(title LIKE ? OR label LIKE ? OR hoster LIKE ?)")
        like = f"%{search.strip()}%"
        params += [like, like, like]
    if series_url:
        where.append("series_url = ?")
        params.append(series_url)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with db.session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM homelab_download_history {clause}", params
        ).fetchone()[0]
        rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM homelab_download_history {clause}"
                " ORDER BY id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )
        ]
    return {"total": total, "items": rows}


# Hours Auto-Sync leaves an episode alone after its n-th failure in a row.
# A hoster in maintenance comes back within hours, a dead one never does.
FAILURE_PAUSE_HOURS = (3, 6, 12, 24)


def failure_pauses(episode_urls, now=None):
    """Episodes that failed lately, mapped to the UTC time their pause ends."""
    return {
        url: until
        for url, (_count, until) in failure_streaks(episode_urls, now=now).items()
        if until
    }


def failure_streaks(episode_urls, now=None):
    """Episodes whose latest attempts failed: url -> (failures in a row, UTC time
    their pause ends or None when it is over).

    Only the latest attempts count: one success ends the streak.
    """
    from datetime import datetime

    _ensure()
    now = now or datetime.now(UTC).replace(tzinfo=None)
    streaks = {}
    with db.session() as conn:
        for url in dict.fromkeys(episode_urls):
            rows = conn.execute(
                "SELECT status, finished_at FROM homelab_download_history"
                " WHERE episode_url = ? AND status IN ('ok', 'present', 'failed')"
                " ORDER BY id DESC LIMIT ?",
                (url, len(FAILURE_PAUSE_HOURS)),
            ).fetchall()
            streak = 0
            for row in rows:
                if row["status"] != "failed":
                    break
                streak += 1
            if not streak:
                continue
            try:
                last = datetime.strptime(rows[0]["finished_at"], "%Y-%m-%d %H:%M:%S")
            except (TypeError, ValueError):
                continue
            until = last + timedelta(hours=FAILURE_PAUSE_HOURS[streak - 1])
            streaks[url] = (streak, until if until > now else None)
    return streaks


def for_episode(episode_url):
    _ensure()
    with db.session() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM homelab_download_history WHERE episode_url = ?"
                " ORDER BY id DESC LIMIT 20",
                (episode_url,),
            )
        ]


def _hevc_stats():
    """Written by an optional external HEVC conversion job, if one runs."""
    name = os.environ.get("ANIWORLD_HEVC_STATS_FILE", "")
    if not name:
        return None
    path = Path(name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        before = float(data.get("before_mb") or 0)
        after = float(data.get("after_mb") or 0)
        return {
            "files": int(data.get("files") or 0),
            "before_mb": before,
            "after_mb": after,
            "saved_mb": max(0.0, before - after),
            "remaining": data.get("remaining"),
            "updated": str(data.get("updated") or ""),
        }
    except (TypeError, ValueError):
        return None


def stats(weeks=8):
    """Weekly volume, hoster reliability over 30 days and overall totals."""
    _ensure()
    weeks = max(1, min(int(weeks or 8), 52))
    with db.session() as conn:
        weekly = [
            dict(r)
            for r in conn.execute(
                "SELECT strftime('%Y-W%W', finished_at, 'localtime') AS week,"
                " MIN(date(finished_at, 'localtime')) AS first_day,"
                " COUNT(*) AS episodes, COALESCE(SUM(size), 0) AS bytes"
                " FROM homelab_download_history WHERE status = 'ok'"
                " AND finished_at >= datetime('now', ?)"
                " GROUP BY week ORDER BY week",
                (f"-{weeks * 7} days",),
            )
        ]
        hosters = [
            dict(r)
            for r in conn.execute(
                "SELECT hoster,"
                " SUM(status = 'ok') AS ok,"
                " SUM(status IN ('retry', 'failed')) AS failed,"
                " AVG(CASE WHEN status = 'ok' AND seconds > 0 AND size > 0"
                "     THEN size * 8.0 / seconds / 1000000 END) AS mbit"
                " FROM homelab_download_history"
                " WHERE finished_at >= datetime('now', '-30 days')"
                " AND status != 'present' AND hoster != ''"
                " GROUP BY hoster ORDER BY ok DESC"
            )
        ]
        total = dict(
            conn.execute(
                "SELECT COUNT(*) AS episodes, COALESCE(SUM(size), 0) AS bytes,"
                " MIN(finished_at) AS since"
                " FROM homelab_download_history WHERE status = 'ok'"
            ).fetchone()
        )
        # Monday-based current week, empty when nothing came in yet
        this_week = dict(
            conn.execute(
                "SELECT COUNT(*) AS episodes, COALESCE(SUM(size), 0) AS bytes"
                " FROM homelab_download_history WHERE status = 'ok'"
                " AND date(finished_at, 'localtime') >="
                " date('now', 'localtime', '-6 days', 'weekday 1')"
            ).fetchone()
        )
        failed_30 = conn.execute(
            "SELECT COUNT(*) FROM homelab_download_history WHERE status = 'failed'"
            " AND finished_at >= datetime('now', '-30 days')"
        ).fetchone()[0]
    for row in hosters:
        tries = (row["ok"] or 0) + (row["failed"] or 0)
        row["rate"] = round(100.0 * (row["ok"] or 0) / tries) if tries else None
        row["mbit"] = round(row["mbit"], 1) if row["mbit"] else None
    total["failed_30d"] = failed_30
    return {
        "weekly": weekly,
        "this_week": this_week,
        "hosters": hosters,
        "total": total,
        "hevc": _hevc_stats(),
    }


RANGES = ("week", "month", "30d", "all")


def _range_bounds(conn, rng):
    """First and last bucket day plus the bucket unit for one range tab."""
    today = date.fromisoformat(
        conn.execute("SELECT date('now', 'localtime')").fetchone()[0]
    )
    monday = today - timedelta(days=today.weekday())
    if rng == "week":
        return monday, monday + timedelta(days=6), "day", today
    if rng == "month":
        return today.replace(day=1), today, "day", today
    if rng == "30d":
        return today - timedelta(days=29), today, "day", today
    first = conn.execute(
        "SELECT MIN(date(finished_at, 'localtime')) FROM homelab_download_history"
    ).fetchone()[0]
    start = date.fromisoformat(first) if first else today
    start = min(start, today)
    return start - timedelta(days=start.weekday()), monday, "week", today


def range_stats(rng="week"):
    """Totals, a bar series and hoster reliability for one range tab.

    ``week`` is the Monday-based current week, ``month`` the calendar month so
    far, ``30d`` the last 30 days and ``all`` everything, bucketed per week.
    Attempts that found the file already there count nowhere.
    """
    _ensure()
    rng = rng if rng in RANGES else "week"
    with db.session() as conn:
        start, end, unit, today = _range_bounds(conn, rng)
        since = start.isoformat()
        day_sql = "date(finished_at, 'localtime')"
        totals = dict(
            conn.execute(
                "SELECT COALESCE(SUM(status = 'ok'), 0) AS episodes,"
                " COALESCE(SUM(CASE WHEN status = 'ok' THEN size END), 0) AS bytes,"
                " COALESCE(SUM(status = 'retry'), 0) AS retry,"
                " COALESCE(SUM(status = 'failed'), 0) AS failed,"
                " COALESCE(SUM(status = 'present'), 0) AS present"
                f" FROM homelab_download_history WHERE {day_sql} >= ?",
                (since,),
            ).fetchone()
        )
        days = {
            r["day"]: (r["episodes"], r["bytes"])
            for r in conn.execute(
                f"SELECT {day_sql} AS day, COUNT(*) AS episodes,"
                " COALESCE(SUM(size), 0) AS bytes"
                " FROM homelab_download_history WHERE status = 'ok'"
                f" AND {day_sql} >= ? GROUP BY day",
                (since,),
            )
        }
        hosters = [
            dict(r)
            for r in conn.execute(
                "SELECT hoster, SUM(status = 'ok') AS ok,"
                " SUM(status = 'retry') AS retry, SUM(status = 'failed') AS failed,"
                " SUM(CASE WHEN status = 'ok' AND size > 0 AND seconds > 0"
                "     THEN size END) AS timed_bytes,"
                " SUM(CASE WHEN status = 'ok' AND size > 0 AND seconds > 0"
                "     THEN seconds END) AS timed_seconds"
                " FROM homelab_download_history"
                f" WHERE {day_sql} >= ? AND status != 'present' AND hoster != ''"
                " GROUP BY hoster ORDER BY ok DESC, hoster",
                (since,),
            )
        ]

    step = timedelta(days=7 if unit == "week" else 1)
    buckets = []
    current = start
    while current <= end:
        episodes = size = 0
        for offset in range(7 if unit == "week" else 1):
            hit = days.get((current + timedelta(days=offset)).isoformat())
            if hit:
                episodes += hit[0]
                size += hit[1] or 0
        buckets.append(
            {
                "date": current.isoformat(),
                "episodes": episodes,
                "bytes": size,
                "future": current > today,
            }
        )
        current += step

    attempts = totals["episodes"] + totals["retry"] + totals["failed"]
    totals["attempts"] = attempts
    totals["rate"] = round(100.0 * totals["episodes"] / attempts) if attempts else None
    for row in hosters:
        ok = row["ok"] or 0
        tries = ok + (row["retry"] or 0) + (row["failed"] or 0)
        row["rate"] = round(100.0 * ok / tries) if tries else None
        seconds = row.pop("timed_seconds") or 0
        size = row.pop("timed_bytes") or 0
        row["bytes_per_s"] = round(size / seconds) if seconds and size else None
    return {
        "range": rng,
        "unit": unit,
        "start": since,
        "end": end.isoformat(),
        "today": today.isoformat(),
        "totals": totals,
        "buckets": buckets,
        "hosters": hosters,
    }


def library_place(path_text, roots, separated, lang_folders=()):
    """Title folder a file sits in: ``{folder, where, query}`` or None.

    Pure path arithmetic, no disk access: ``roots`` are ``(name, path_id,
    root)`` like paths.download_roots(). ``where`` is the label the library
    and /series use (``Default`` or ``Default / German Dub``), ``query`` the
    query string for /api/library/poster.
    """
    if not path_text:
        return None
    try:
        target = Path(path_text)
    except (TypeError, ValueError):
        return None
    # the deepest root first: a custom path may sit inside the default one
    for name, path_id, root in sorted(
        roots, key=lambda r: len(str(r[2])), reverse=True
    ):
        try:
            parts = target.relative_to(root).parts
        except ValueError:
            continue
        query = {}
        where = name
        if separated:
            if len(parts) < 3 or parts[0] not in lang_folders:
                return None
            query["lang_folder"] = parts[0]
            where = f"{name} / {parts[0]}"
            parts = parts[1:]
        if len(parts) < 2 or parts[0].startswith("."):
            return None
        if path_id:
            query["path_id"] = path_id
        query["folder"] = parts[0]
        return {"folder": parts[0], "where": where, "query": urlencode(query)}
    return None


def poster_query(path_text, roots, separated, lang_folders=()):
    """Query string for /api/library/poster of the title folder a file sits in."""
    place = library_place(path_text, roots, separated, lang_folders)
    return place["query"] if place else None


def series_places(results, roots, separated, lang_folders=()):
    """``series_url -> [place, ...]`` from the library check report rows.

    The fallback for rows without a file path: the report already knows which
    title folder belongs to which series and names its location by label
    (``Default`` or ``Default / German Dub``, as completeness writes them).
    Each place is ``{folder, where, query, lang}``.
    """
    places = {}
    for name, path_id, _root in roots:
        if separated:
            for lang in lang_folders:
                places[f"{name} / {lang}"] = (path_id, lang)
        else:
            places[name] = (path_id, None)
    found = {}
    for row in results or ():
        url = str(row.get("series_url") or "").rstrip("/")
        folder = row.get("folder")
        where = row.get("where")
        place = places.get(where)
        if not url or not folder or place is None:
            continue
        query = {}
        if place[1]:
            query["lang_folder"] = place[1]
        if place[0]:
            query["path_id"] = place[0]
        query["folder"] = folder
        found.setdefault(url, []).append(
            {
                "folder": folder,
                "where": where,
                "query": urlencode(query),
                "lang": place[1],
            }
        )
    return found


def pick_place(candidates, language=""):
    """The copy in the row's language folder if there is one, else the first."""
    if not candidates:
        return None
    for place in candidates:
        if language and place.get("lang") == language:
            return place
    return candidates[0]


def series_poster_queries(results, roots, separated, lang_folders=()):
    """``series_url -> poster query`` (the first copy) from the report rows."""
    return {
        url: found[0]["query"]
        for url, found in series_places(results, roots, separated, lang_folders).items()
    }
