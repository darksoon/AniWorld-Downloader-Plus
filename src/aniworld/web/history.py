"""Homelab: per-episode download history and a small statistics view.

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
import threading
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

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
            for statement in _INDEXES:
                conn.execute(statement)
        _ready = target


def episode_label(url: str) -> str:
    """S01E05, Film 2 or the last URL segment."""
    m = re.search(r"staffel-(\d+)/episode-(\d+)", url or "")
    if m:
        return f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}"
    m = re.search(r"/filme?/film-(\d+)", url or "")
    if m:
        return f"Film {m.group(1)}"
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
    """Written nightly by the HEVC conversion on terra, if it runs."""
    path = Path(
        os.environ.get(
            "ANIWORLD_HEVC_STATS_FILE", "/mnt/data/Serien/.anime2hevc-stats.json"
        )
    )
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
        # Homelab: Monday-based current week, empty when nothing came in yet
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


def poster_query(path_text, roots, separated, lang_folders=()):
    """Query string for /api/library/poster of the title folder a file sits in.

    Pure path arithmetic, no disk access: ``roots`` are ``(name, path_id,
    root)`` like paths.download_roots(). None when the file is not inside a
    title folder of a known root.
    """
    if not path_text:
        return None
    try:
        target = Path(path_text)
    except (TypeError, ValueError):
        return None
    # the deepest root first: a custom path may sit inside the default one
    for _name, path_id, root in sorted(
        roots, key=lambda r: len(str(r[2])), reverse=True
    ):
        try:
            parts = target.relative_to(root).parts
        except ValueError:
            continue
        query = {}
        if separated:
            if len(parts) < 3 or parts[0] not in lang_folders:
                return None
            query["lang_folder"] = parts[0]
            parts = parts[1:]
        if len(parts) < 2 or parts[0].startswith("."):
            return None
        if path_id:
            query["path_id"] = path_id
        query["folder"] = parts[0]
        return urlencode(query)
    return None


def series_poster_queries(results, roots, separated, lang_folders=()):
    """``series_url -> poster query`` from the library check report rows.

    The fallback for rows without a file path: the report already knows which
    title folder belongs to which series and names its location by label
    (``Default`` or ``Default / German Dub``, as completeness writes them).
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
        place = places.get(row.get("where"))
        if not url or not folder or place is None or url in found:
            continue
        query = {}
        if place[1]:
            query["lang_folder"] = place[1]
        if place[0]:
            query["path_id"] = place[0]
        query["folder"] = folder
        found[url] = urlencode(query)
    return found
