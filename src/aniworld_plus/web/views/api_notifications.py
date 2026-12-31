"""The bell in the app bar.

GET /api/notifications builds a short list of things worth knowing about from
data the app already keeps. Nothing is stored for it: every answer is derived
from the queue, the download history, the queue pause, the free disk space and
the last library check.

Each event carries a stable ``id``. What was read is kept on the server
(``notification_reads``), so the phone and the PC agree, plus a ``read``
flag per event. An ISO ``time`` in UTC (or None for a state that is
simply ongoing, such as a paused queue), a ``kind`` for the icon, an English
``text`` plus the ``params`` the page needs to word it in another language, and
a ``link`` inside the app.

Ongoing states come first, then everything else newest first.
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime

from flask import current_app, jsonify, request

from ...logger import get_logger
from .. import db

logger = get_logger(__name__)

DEFAULT_LIMIT = 30
MAX_LIMIT = 50
HISTORY_DAYS = 14


def register(bp):
    bp.add_url_rule("/notifications", view_func=notifications)
    bp.add_url_rule("/notifications/read", view_func=mark_read, methods=["POST"])
    bp.add_url_rule("/storage", view_func=storage)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _iso(value):
    """'2026-12-17 08:46:52' (SQLite, UTC) or an ISO string -> ISO UTC with Z."""
    if not value:
        return None
    if isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(value, UTC)
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _errors(raw):
    try:
        errors = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return errors if isinstance(errors, list) else []


def _failed_count(errors):
    urls = {e.get("url") for e in errors if isinstance(e, dict) and e.get("url")}
    return len(urls) or len(errors)


def _plural(n, one, many):
    return one if n == 1 else many


def _is_admin():
    """Same rule as the rest of the app: no auth means everyone is an admin."""
    from .. import apikeys

    key = apikeys.current()
    if key:
        return key["scope"] == "admin"
    if not current_app.config.get("AUTH_ENABLED", False):
        return True
    from ..auth import get_current_user

    user = get_current_user()
    return bool(user and user["role"] == "admin")


def _event(eid, kind, text, *, time_=None, link="", params=None, ongoing=False):
    return {
        "id": eid,
        "kind": kind,
        "time": time_,
        "ongoing": ongoing,
        "text": text,
        "params": params or {},
        "link": link,
    }


# ---------------------------------------------------------------------------
# Downloads: the queue first, the history for items cleared from the queue
# ---------------------------------------------------------------------------
def _download_text(title, ok, failed):
    if ok and failed:
        return (
            f"{title} · {ok} {_plural(ok, 'episode', 'episodes')} downloaded, "
            f"{failed} failed"
        )
    if failed:
        return f"{title} · {failed} {_plural(failed, 'episode', 'episodes')} failed"
    return f"{title} · {ok} {_plural(ok, 'episode', 'episodes')} downloaded"


def _download_event(eid, title, ok, failed, when, link_ok, link_failed):
    if failed:
        kind = "partial" if ok else "failed"
        link = link_failed
    else:
        kind = "done"
        link = link_ok
    return _event(
        eid,
        kind,
        _download_text(title, ok, failed),
        time_=when,
        link=link,
        params={"title": title, "ok": ok, "failed": failed},
    )


def _queue_events(conn):
    """Finished queue items, captchas waiting for a hand."""
    events = []
    finished_ids = set()
    rows = db._rows(
        conn,
        "SELECT id, title, status, total_episodes, errors, captcha_url, parked, username, "
        "parked_at, created_at, started_at, completed_at FROM download_queue "
        "WHERE (status IN ('completed', 'failed') AND completed_at IS NOT NULL) "
        "OR (status = 'queued' AND parked = 1) "
        "OR (status = 'running' AND captcha_url IS NOT NULL AND captcha_url != '') "
        "ORDER BY COALESCE(completed_at, created_at) DESC, id DESC LIMIT 60",
    )
    history_counts = _history_counts_by_queue(conn, [r["id"] for r in rows])
    for row in rows:
        title = row["title"] or "?"
        if row["status"] == "running":
            events.append(
                _event(
                    f"captcha:{row['id']}",
                    "captcha",
                    f"{title} · a captcha needs solving now",
                    time_=_iso(row["started_at"]),
                    link=f"/queue#captcha={row['id']}",
                    params={"title": title},
                    ongoing=True,
                )
            )
            continue
        if row["parked"]:
            waiting = int(row["total_episodes"] or 0)
            events.append(
                _event(
                    f"parked:{row['id']}",
                    "captcha",
                    f"{title} · {waiting} "
                    f"{_plural(waiting, 'episode waits', 'episodes wait')} for a captcha",
                    time_=_iso(row["parked_at"] or row["created_at"]),
                    link="/queue",
                    params={"title": title, "n": waiting},
                    ongoing=True,
                )
            )
            continue
        finished_ids.add(row["id"])
        failed = _failed_count(_errors(row["errors"]))
        total = int(row["total_episodes"] or 0)
        counted = history_counts.get(row["id"])
        if counted and counted["ok"]:
            ok = counted["ok"]
        elif row["status"] == "failed":
            ok = 0  # a failed item stopped somewhere; only the history knows where
        else:
            ok = max(0, total - failed)
        if row["status"] == "failed":
            failed = max(failed, total - ok, 1)
        event = _download_event(
            f"dl:{row['id']}",
            title,
            ok,
            failed,
            _iso(row["completed_at"]),
            "/history",
            "/queue",
        )
        if failed:
            # everything again, or only what failed of a finished item
            again = "retry" if row["status"] == "failed" else "resume"
            event["again"] = f"/api/queue/{row['id']}/{again}"
            event["owner"] = row["username"]
        events.append(event)
    return events, finished_ids


def _history_counts_by_queue(conn, queue_ids):
    from .. import history

    queue_ids = [q for q in queue_ids if q]
    if not queue_ids:
        return {}
    history._ensure()
    marks = ",".join("?" * len(queue_ids))
    counts = {}
    for row in conn.execute(
        "SELECT queue_id, SUM(status = 'ok') AS ok FROM homelab_download_history "
        f"WHERE queue_id IN ({marks}) GROUP BY queue_id",
        queue_ids,
    ):
        counts[row["queue_id"]] = {"ok": row["ok"] or 0}
    return counts


def _history_events(conn, skip_queue_ids):
    """Downloads whose queue item is gone: one event per item, or per title
    and day for rows that carry no queue id."""
    from .. import history

    history._ensure()
    known = {r["id"] for r in conn.execute("SELECT id FROM download_queue")}
    rows = conn.execute(
        "SELECT CASE WHEN COALESCE(queue_id, 0) > 0 THEN 'q' || queue_id "
        "ELSE 'd' || date(finished_at) || ':' || title END AS grp, "
        "MAX(COALESCE(queue_id, 0)) AS queue_id, MAX(title) AS title, "
        "SUM(status = 'ok') AS ok, SUM(status = 'failed') AS failed, "
        "MAX(finished_at) AS last FROM homelab_download_history "
        "WHERE finished_at >= datetime('now', ?) AND status IN ('ok', 'failed') "
        "GROUP BY grp ORDER BY last DESC LIMIT 60",
        (f"-{HISTORY_DAYS} days",),
    ).fetchall()
    events = []
    for row in rows:
        queue_id = row["queue_id"] or 0
        if queue_id and (queue_id in skip_queue_ids or queue_id in known):
            # still in the queue: the queue row speaks for it (or it runs)
            continue
        ok, failed = row["ok"] or 0, row["failed"] or 0
        if not ok and not failed:
            continue
        title = row["title"] or "?"
        eid = f"dl:{queue_id}" if queue_id else f"hist:{row['grp'][1:]}"
        events.append(
            _download_event(
                eid,
                title,
                ok,
                failed,
                _iso(row["last"]),
                "/history",
                "/history",
            )
        )
    return events


# ---------------------------------------------------------------------------
# States: pause, throttle, disks, worker
# ---------------------------------------------------------------------------
def _pause_events():
    from .. import queue_pause

    held = queue_pause.blocked()
    if not held:
        return []
    if held["reason"] == "manual":
        return [
            _event(
                "pause:manual",
                "pause",
                "Downloads are paused",
                link="/queue",
                ongoing=True,
            )
        ]
    if held["reason"] == "throttle":
        until = held.get("until")
        site = held.get("site") or ""
        return [
            _event(
                f"pause:throttle:{int(until or 0)}",
                "throttle",
                f"{site or 'A site'} is throttling, downloads wait until "
                f"{_iso(until) or 'later'}",
                time_=_iso(time.time()),
                link="/queue",
                params={"site": site, "until": _iso(until)},
                ongoing=True,
            )
        ]
    # A closed download window is the schedule doing its job, not news
    return []


def _system_events():
    """Low disk, unreachable storage, a dead worker. The disks come from the
    background measurement, a stuck mount never blocks the bell."""
    events = []
    try:
        from .. import disk_guard, diskwatch, worker

        if not worker.is_alive():
            events.append(
                _event(
                    "system:worker",
                    "problem",
                    "The download worker is not running",
                    link="/queue",
                    ongoing=True,
                )
            )
        needed = disk_guard.min_free_bytes()
        for location in (diskwatch.snapshot() or {}).get("locations", []):
            label = location["label"]
            free = location["free"]
            if free is None or not location["exists"]:
                events.append(
                    _event(
                        f"disk:gone:{label}",
                        "disk",
                        f"Storage unavailable: {label}",
                        link="/library",
                        params={"label": label},
                        ongoing=True,
                    )
                )
            elif needed and free < needed:
                gb = round(free / 1024**3, 1)
                events.append(
                    _event(
                        f"disk:low:{label}",
                        "disk",
                        f"Low disk space: {label} ({gb} GB free)",
                        link="/library",
                        params={"label": label, "gb": gb},
                        ongoing=True,
                    )
                )
    except Exception as exc:  # the bell must never break a page
        logger.debug("notifications: system check failed: %s", exc)
    return events


# ---------------------------------------------------------------------------
# Saved site logins that stopped working
# ---------------------------------------------------------------------------
_LOGIN_WINDOW = 86400  # a fallback older than a day is no longer news


def _login_events(now=None):
    """A saved login (remember token) that no longer gives hosters.

    Downloads still work through the normal route, so nothing fails and this
    would go unnoticed. The id carries the day, so the bell shows it as new
    at most once a day while it keeps happening.
    """
    from ...models.common.http import PLAYER_ACCOUNT_SETTINGS, saved_login_fallbacks

    now = time.time() if now is None else now
    events = []
    for host, entry in sorted(saved_login_fallbacks().items()):
        last = entry.get("last") or 0
        if now - last > _LOGIN_WINDOW:
            continue
        # It gave hosters today: only the number per visit was used up
        if entry.get("ok") and now - entry["ok"] < _LOGIN_WINDOW:
            continue
        day = datetime.fromtimestamp(last, UTC).strftime("%Y-%m-%d")
        setting = PLAYER_ACCOUNT_SETTINGS.get(host, "")
        events.append(
            _event(
                f"login:{host}:{day}",
                "login",
                f"The saved login for {host} no longer gives hosters. "
                f"Renew the token ({setting}).",
                time_=_iso(last),
                link="/settings",
                params={"host": host, "setting": setting, "count": entry["count"]},
            )
        )
    return events


# ---------------------------------------------------------------------------
# Library check
# ---------------------------------------------------------------------------
def _library_events():
    from .. import completeness
    from ..settings_store import library_enabled

    if not library_enabled():
        return []
    try:
        report = completeness.state().get("report") or {}
    except Exception:  # pragma: no cover - best effort
        return []
    finished = report.get("finished_at")
    if not finished:
        return []
    missing = int(report.get("missing_episodes") or 0)
    incomplete = int(report.get("incomplete") or 0)
    checked = int(report.get("checked") or 0)
    if missing:
        text = (
            f"Library check finished · {missing} "
            f"{_plural(missing, 'episode', 'episodes')} missing in {incomplete} "
            f"{_plural(incomplete, 'title', 'titles')}"
        )
        kind = "library_missing"
    else:
        text = f"Library check finished · all {checked} titles complete"
        kind = "library"
    return [
        _event(
            f"library:{finished}",
            kind,
            text,
            time_=_iso(finished),
            link="/library",
            params={"missing": missing, "titles": incomplete, "checked": checked},
        )
    ]


def _watchlist_events():
    """A watched series came out in the wanted language (last 7 days)."""
    from .. import watchlist

    events = []
    try:
        entries = watchlist.entries()
    except Exception:  # pragma: no cover - best effort
        return []
    cutoff = datetime.now(UTC).timestamp() - 7 * 86400
    for entry in entries:
        found = entry.get("found_at")
        if not found:
            continue
        try:
            moment = datetime.strptime(found, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        except ValueError:
            continue
        if moment.timestamp() < cutoff:
            continue
        title = entry.get("title") or ""
        events.append(
            _event(
                f"watch:{entry['id']}:{found}",
                "watch",
                f"{title} is out in {entry.get('language')}, episodes queued",
                time_=_iso(found),
                link="/queue",
                params={"title": title, "language": entry.get("language")},
            )
        )
    return events


def _request_events():
    """What became of the requests of whoever is signed in (last 7 days).

    A finished download has an event of its own already.
    """
    from .. import requests as download_requests
    from ..auth import get_current_user

    user = get_current_user() if current_app.config.get("AUTH_ENABLED") else None
    if not user:
        return []
    events = []
    for row in download_requests.decided_for(user["id"], days=7):
        declined = row["status"] == download_requests.DECLINED
        title, reason = row["title"] or "?", row["reason"] or ""
        text = f"{title} was {'declined' if declined else 'approved'}"
        if declined and reason:
            text += f": {reason}"
        events.append(
            _event(
                f"request:{row['id']}:{row['decided_at']}",
                "request",
                text,
                time_=_iso(row["decided_at"]),
                link="/requests",
                params={"title": title, "declined": declined, "reason": reason},
            )
        )
    return events


def _calendar_events():
    """The German dub of a series you hold with subtitles got a date."""
    from .. import release_calendar

    try:
        rows = release_calendar.news()
    except Exception:  # pragma: no cover - best effort
        return []
    events = []
    for row in rows:
        day = datetime.strptime(row["date"], "%Y-%m-%d").strftime("%d.%m.")
        events.append(
            _event(
                f"calendar:{row['key']}",
                "calendar",
                f"{row['title']} S{row['season']:02d}E{row['episode']:02d} "
                f"comes in German on {day}",
                time_=_iso(row["created_at"]),
                link="/calendar",
                params={
                    "title": row["title"],
                    "season": row["season"],
                    "episode": row["episode"],
                    "date": day,
                },
            )
        )
    return events


# ---------------------------------------------------------------------------
# Building and the view
# ---------------------------------------------------------------------------
def _sort_key(event):
    # ongoing states first, then newest first; ties broken by id for a stable list
    return (0 if event["ongoing"] else 1, _neg_time(event["time"]), event["id"])


def _neg_time(value):
    if not value:
        return 0.0
    try:
        moment = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return 0.0
    return -moment.timestamp()


def build(limit=DEFAULT_LIMIT, admin=True):
    """Every event, ordered and cut to ``limit``."""
    events = []
    with db.session() as conn:
        queue, finished_ids = _queue_events(conn)
        events += queue
        events += _history_events(conn, finished_ids)
    events += _pause_events()
    events += _system_events()
    if admin:
        # the library report is an admin page; plain users do not see it
        events += _library_events()
        events += _watchlist_events()
        events += _calendar_events()
        events += _login_events()
    else:
        events += _request_events()

    seen = set()
    unique = []
    for event in sorted(events, key=_sort_key):
        if event["id"] in seen:
            continue
        seen.add(event["id"])
        unique.append(event)
    return unique[:limit]


# ---------------------------------------------------------------------------
# Read state, shared by every browser
# ---------------------------------------------------------------------------
_READS = """
CREATE TABLE IF NOT EXISTS notification_reads (
    key TEXT PRIMARY KEY,
    ongoing INTEGER NOT NULL DEFAULT 0,
    read_at TEXT NOT NULL DEFAULT (datetime('now'))
)
"""
# "Mark all as read" stores its moment here: every event up to then is read
_ALL = "__all__"
# The queue row and, once it is cleared, the history name the same download
# a few seconds apart: still the same event
_SAME_EVENT_SECONDS = 120


# Marks of a user who is no admin carry their id in front
_SCOPED = re.compile(r"user\d*\|")


def read_key(event):
    """A finished download or parked item can come back under the same id
    (retried, parked again); its time makes the second round new again."""
    if event["id"].startswith(("dl:", "parked:")):
        return f"{event['id']}@{event.get('time') or ''}"
    return event["id"]


def _parse_iso(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _scope():
    """Whose read marks count: the admins share theirs, a user has own ones."""
    if _is_admin():
        return ""
    from ..auth import get_current_user

    return f"user{(get_current_user() or {}).get('id', '')}|"


def _load_reads(conn, scope=""):
    conn.execute(_READS)
    return {
        row[0][len(scope) :]: row[1]
        for row in conn.execute("SELECT key, read_at FROM notification_reads")
        if (_SCOPED.match(row[0]) or [""])[0] == scope
    }


def apply_read_state(events, scope=""):
    """Set ``read`` on every event; forget reads that cannot matter any more."""
    with db.session() as conn:
        reads = _load_reads(conn, scope)
        all_at = _parse_iso(reads.get(_ALL))
        stamped = {}
        for key in reads:
            event_id, at, when = key.partition("@")
            if at:
                stamped.setdefault(event_id, []).append(_parse_iso(when))
        for event in events:
            key = read_key(event)
            read = key in reads
            moment = _parse_iso(event.get("time"))
            if not read and moment and all_at and moment <= all_at:
                read = True
            if not read and moment and "@" in key:
                read = any(
                    other
                    and abs((moment - other).total_seconds()) <= _SAME_EVENT_SECONDS
                    for other in stamped.get(event["id"], ())
                )
            event["read"] = read
        # An ongoing state that is over may come back later: then it is new
        live = {read_key(event) for event in events}
        over = [(scope + key,) for key in reads if key != _ALL and key not in live]
        conn.executemany(
            "DELETE FROM notification_reads WHERE ongoing = 1 AND key = ?", over
        )
        conn.execute(
            "DELETE FROM notification_reads WHERE substr(key, -length(?)) != ? "
            "AND read_at < datetime('now', ?)",
            (_ALL, _ALL, f"-{HISTORY_DAYS + 7} days"),
        )
    return events


def notifications():
    try:
        limit = int(request.args.get("limit", DEFAULT_LIMIT))
    except ValueError:
        return jsonify({"error": "limit must be a whole number"}), 400
    limit = max(1, min(limit, MAX_LIMIT))
    events = apply_read_state(build(limit, admin=_is_admin()), _scope())
    _only_own_retries(events)
    return jsonify(
        {
            "events": events,
            "now": _iso(time.time()),
        }
    )


def _only_own_retries(events):
    """Nobody is offered to repeat a download of somebody else."""
    from .api_queue import _may_manage, _viewer

    viewer = _viewer()
    for event in events:
        if "again" in event and not _may_manage(
            viewer, {"username": event.pop("owner")}
        ):
            del event["again"]


def mark_read():
    """``{"all": true}`` or ``{"keys": [...]}`` as the events' ``read_key``."""
    data = request.get_json(silent=True) or {}
    events = build(MAX_LIMIT, admin=_is_admin())
    ongoing = {read_key(e) for e in events if e.get("ongoing") or not e.get("time")}
    if data.get("all"):
        keys = [read_key(e) for e in events]
    else:
        keys = [str(k) for k in data.get("keys") or [] if isinstance(k, str)][
            :MAX_LIMIT
        ]
    scope = _scope()
    with db.session() as conn:
        conn.execute(_READS)
        if data.get("all"):
            conn.execute(
                "INSERT INTO notification_reads (key, read_at) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET read_at = excluded.read_at",
                (scope + _ALL, _iso(time.time())),
            )
        for key in keys:
            conn.execute(
                "INSERT INTO notification_reads (key, ongoing) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET read_at = datetime('now')",
                (scope + key, 1 if key in ongoing else 0),
            )
    return jsonify({"ok": True, "marked": len(keys)})


# ---------------------------------------------------------------------------
# Storage widget in the sidebar
# ---------------------------------------------------------------------------
def _storage_usage(measured):
    """Used and total bytes of the disk the default download path lives on,
    or None when that cannot be read (stale mount, missing drive).

    ``low`` uses the same ANIWORLD_MIN_FREE_GB minimum as the worker's disk
    guard and /api/settings/disk-space, so every place agrees on "full"."""
    from .. import disk_guard

    if not measured or measured.get("free") is None or not measured.get("total"):
        return None
    total, free = measured["total"], measured["free"]
    used = total - free
    needed = disk_guard.min_free_bytes()
    return {
        "total_bytes": total,
        "used_bytes": used,
        "free_bytes": free,
        "percent": round(used / total * 100, 1),
        "low": bool(needed and free < needed),
    }


def storage():
    """GET /api/storage: how full the download target is. ``storage`` is None
    when it cannot be read (or is not measured yet); no path is given out."""
    from .. import diskwatch, paths

    try:
        key = str(paths.default_download_path())
    except Exception as exc:
        logger.debug("storage: no download path: %s", exc)
        return jsonify({"storage": None})
    measured = (diskwatch.snapshot() or {}).get("storage")
    if measured and measured.get("key") != key:
        # a new download path was saved: measure it, report it on the next poll
        diskwatch.refresh_soon()
        measured = None
    try:
        value = _storage_usage(measured)
    except Exception as exc:  # the sidebar must never break a page
        logger.debug("storage: check failed: %s", exc)
        value = None
    return jsonify({"storage": value})
