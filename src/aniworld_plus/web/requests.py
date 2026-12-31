"""Download requests: users ask, admins decide (the Jellyseerr way).

With the login on, a user without the "auto-approve" permission does not
queue a download directly. The download dialog sends the same data as
always; it is stored here as a request. An admin approves it (optionally into
another library) or declines it with a reason. An approved request becomes an
ordinary queue item; its state follows the queue item to "available" or
"failed", so the user sees what became of it.
"""

import json
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from ..logger import get_logger
from . import db

logger = get_logger(__name__)

PENDING, APPROVED, DECLINED, AVAILABLE, FAILED, CLOSED = (
    "pending",
    "approved",
    "declined",
    "available",
    "failed",
    "closed",  # approved, but the queue item is gone before its end was seen
)
STATUSES = (PENDING, APPROVED, DECLINED, AVAILABLE, FAILED, CLOSED)
MAX_EPISODES = 5000
MAX_OPEN_PER_USER = 50
BY_ITSELF = "*"  # decided_by of a request nobody had to approve; no name has a "*"
PUSHES_PER_HOUR = 10  # messages one user can cause

_push_lock = threading.Lock()
_free_lock = threading.Lock()
_pushed = {}  # user id -> moments of the last hour
# what a request keeps of the download dialog's data; nothing else is stored
_KEEP = (
    "title",
    "series_url",
    "language",
    "provider",
    "custom_path_id",
    "mangafire_format",
    "poster",
)
_OPEN = (PENDING, APPROVED)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    series_url TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL,
    episodes INTEGER NOT NULL DEFAULT 0,
    language TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    queue_id INTEGER,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at TEXT,
    decided_by TEXT
)
"""


def _ensure(conn):
    conn.execute(_SCHEMA)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_requests_status ON homelab_requests (status)"
    )


def enabled():
    return os.getenv("ANIWORLD_REQUESTS", "1") != "0"


def weekly_limit():
    """Requests a user may make per 7 days; 0 means no limit."""
    try:
        return max(0, int(os.getenv("ANIWORLD_REQUEST_LIMIT", "0")))
    except ValueError:
        return 0


def daily_free():
    """Episodes a user may load per 24 hours without anybody's approval."""
    try:
        return max(0, int(os.getenv("ANIWORLD_REQUEST_FREE_EPISODES", "0")))
    except ValueError:
        return 0


def must_request(user):
    """True when this signed-in user's downloads go through a request."""
    if not enabled() or not user or user.get("role") == "admin":
        return False
    row = db.get_user(user["id"])
    return not (row and row.get("auto_approve"))


def _now():
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _used(conn, user_id):
    since = (datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    row = conn.execute(
        "SELECT COUNT(*) FROM homelab_requests WHERE user_id = ? AND created_at >= ?",
        (user_id, since),
    ).fetchone()
    return int(row[0]) if row else 0


def used_this_week(user_id):
    with db.session() as conn:
        _ensure(conn)
        return _used(conn, user_id)


class RequestError(Exception):
    """A request that cannot be made or decided; the text is safe to show."""


PUBLIC_ERRORS = (
    "A request needs the series it is for",
    "No such request",
    "Only an open request of your own can be withdrawn",
    "The episodes do not belong to this series",
    "The request could not be queued",
    "These episodes are already in the queue",
    "This request was decided already",
    "The request has grown since you opened it, have another look",
)


def public_error(exc):
    """The known text for an error, never the text of an unexpected one."""
    text = str(exc)
    known = (
        *PUBLIC_ERRORS,
        f"At most {MAX_EPISODES} episodes per request",
        f"At most {MAX_OPEN_PER_USER} open requests",
        f"Limit reached: {weekly_limit()} requests per 7 days",
    )
    return next((m for m in known if m == text), "The request could not be handled")


def _clean_poster(value):
    """Only the app's own image proxy: an outside address would be loaded by
    the admin's browser, an app path like /logout would act in their name."""
    if (
        isinstance(value, str)
        and len(value) < 2000
        and value.startswith("/api/proxy-image?")
    ):
        return value
    return None


def _place(url):
    """(site name, path in lower case) of a supported page, or None."""
    from ..config import MEDIATHEK_PATTERN
    from ..models.mediathek.api import place
    from ..providers import normalize_url, resolve_provider

    # Its title sits behind the "#" and may hold any character
    if MEDIATHEK_PATTERN.fullmatch(url.strip()):
        return "Mediathek", place(url.strip())
    # "/a/../b" would show the admin series a and load series b
    if ".." in url or "\\" in url or "%2e" in url.lower() or "%2f" in url.lower():
        return None
    try:
        name = resolve_provider(url).name
        path = urlsplit(normalize_url(url)).path.rstrip("/").lower()
    except ValueError:
        return None
    if name == "MegaKino":  # many domains fit, the one shown has to be the one used
        path = (urlsplit(url.strip()).hostname or "") + path
    if name == "Moflix":  # the title's name in the address is optional
        path = "/".join(path.split("/")[:3]) + "/"
    return name, path


def _belongs(series, episode):
    """Is this episode page part of the series page the admin is shown?"""
    if not episode or episode[0] != series[0]:
        return False
    if series[0] == "HanimeTV":  # every episode is a page of its own there
        return True
    # films, MegaKino (#mkep=3) and kinox (?s=1&e=2) keep the series' path
    return episode[1] == series[1] or episode[1].startswith(series[1] + "/")


def _clean(data, episodes):
    """The stored part of a download request, checked. Raises RequestError."""
    from ..providers import normalize_url

    series_url = str(data.get("series_url") or "").strip()
    series = _place(series_url)
    if not series:
        raise RequestError("A request needs the series it is for")
    series_url = normalize_url(series_url).rstrip("/")
    if not all(_belongs(series, _place(str(_key(e) or ""))) for e in episodes):
        raise RequestError("The episodes do not belong to this series")
    kept = {k: data[k] for k in _KEEP if data.get(k) not in (None, "")}
    kept["title"] = str(kept.get("title") or "Unknown")[:300]
    kept["series_url"] = series_url
    kept["language"] = str(kept.get("language") or "German Dub")[:40]
    if "poster" in kept and not _clean_poster(kept["poster"]):
        del kept["poster"]
    return kept


def _same_target(stored, kept):
    return all(
        stored.get(k) == kept.get(k)
        for k in ("provider", "custom_path_id", "mangafire_format")
    )


def _through(request_id, user):
    """Approve a new request that fits into what this user has free today."""
    free = daily_free()
    row = get(request_id)
    # Where the address says nothing about the series, an admin has a look
    if not free or not row or _public(row)["look"]:
        return False
    with _free_lock:
        with db.session() as conn:
            _ensure(conn)
            used = _used_today(conn, user["id"])
        if used + row["episodes"] > free:
            return False
        try:
            queue_id = approve(request_id, BY_ITSELF, seen=row["episodes"])
        except Exception as exc:
            # It stays open, so an admin sees it
            logger.warning(
                "Request %s could not go through: %s", request_id, public_error(exc)
            )
            return False
        # What was in the queue already does not count
        with db.session() as conn:
            conn.execute(
                "UPDATE homelab_requests SET episodes = COALESCE((SELECT total_episodes"
                " FROM download_queue WHERE id = ?), episodes) WHERE id = ?",
                (queue_id, request_id),
            )
    return True


def _used_today(conn, user_id):
    """Episodes this user got in the last 24 hours without an approval."""
    since = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    return conn.execute(
        "SELECT COALESCE(SUM(episodes), 0) FROM homelab_requests"
        " WHERE user_id = ? AND decided_by = ? AND decided_at >= ?",
        (user_id, BY_ITSELF, since),
    ).fetchone()[0]


def _own_way(conn, user, count):
    """Would this many episodes go through as a request of their own?"""
    free, limit = daily_free(), weekly_limit()
    return (
        0 < count
        and _used_today(conn, user["id"]) + count <= free
        and not (limit and _used(conn, user["id"]) >= limit)
    )


def people():
    """Who asked for how much in the last 7 days, the busiest first."""
    since = (datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    with db.session() as conn:
        _ensure(conn)
        rows = conn.execute(
            "SELECT username, COUNT(*) AS requests, SUM(episodes) AS episodes,"
            " SUM(status = ?) AS open FROM homelab_requests WHERE created_at >= ?"
            " GROUP BY user_id, username ORDER BY episodes DESC LIMIT 50",
            (PENDING, since),
        ).fetchall()
    return [dict(row) for row in rows]


def create(user, data, episodes):
    """Store a download request. Returns the new request's id."""
    kept = _clean(data, episodes)
    with db.session() as conn:
        _ensure(conn)
        conn.execute("BEGIN IMMEDIATE")
        # the same series, language and target waiting already: add to it
        for same in conn.execute(
            "SELECT id, payload FROM homelab_requests WHERE user_id = ? AND status = ?"
            " AND series_url = ? AND language = ?",
            (user["id"], PENDING, kept["series_url"], kept["language"]),
        ).fetchall():
            stored = json.loads(same["payload"])
            if not _same_target(stored, kept):
                continue
            known = {_key(e) for e in stored.get("episodes", [])}
            fresh = [e for e in episodes if _key(e) not in known]
            if _own_way(conn, user, len(fresh)):
                episodes = fresh  # they need not wait with the others
                break
            stored["episodes"] += fresh
            if len(stored["episodes"]) > MAX_EPISODES:
                raise RequestError(f"At most {MAX_EPISODES} episodes per request")
            conn.execute(
                "UPDATE homelab_requests SET payload = ?, episodes = ? WHERE id = ?",
                (json.dumps(stored), len(stored["episodes"]), same["id"]),
            )
            return same["id"]
        limit = weekly_limit()
        if limit and _used(conn, user["id"]) >= limit:
            raise RequestError(f"Limit reached: {limit} requests per 7 days")
        open_now = conn.execute(
            "SELECT COUNT(*) FROM homelab_requests WHERE user_id = ? AND status = ?",
            (user["id"], PENDING),
        ).fetchone()[0]
        if open_now >= MAX_OPEN_PER_USER:
            raise RequestError(f"At most {MAX_OPEN_PER_USER} open requests")
        payload = {**kept, "episodes": episodes}
        data = kept
        cur = conn.execute(
            "INSERT INTO homelab_requests (user_id, username, title, series_url, payload,"
            " episodes, language) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                user["id"],
                user.get("username", ""),
                kept["title"],
                kept["series_url"],
                json.dumps(payload),
                len(episodes),
                kept["language"],
            ),
        )
        new_id = cur.lastrowid
    if _through(new_id, user) or not _may_push(user["id"]):
        return new_id
    _push(
        "requests",
        f"📥 Neue Anfrage von {user.get('username', '?')}: {data.get('title', '?')}"
        f" ({len(episodes)} Folge(n), {data.get('language', '')})\n{_base_url()}/requests",
        f"📥 New request from {user.get('username', '?')}: {data.get('title', '?')}"
        f" ({len(episodes)} episode(s), {data.get('language', '')})\n{_base_url()}/requests",
    )
    return new_id


def _key(entry):
    return entry.get("url") if isinstance(entry, dict) else entry


def get(request_id):
    with db.session() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT * FROM homelab_requests WHERE id = ?", (request_id,)
        ).fetchone()
    return dict(row) if row else None


def _public(row):
    out = {k: row[k] for k in row.keys() if k != "payload"}  # noqa: SIM118
    try:
        payload = json.loads(row["payload"])
    except (TypeError, ValueError):
        payload = {}
    out["provider"] = payload.get("provider")
    out["custom_path_id"] = payload.get("custom_path_id")
    out["poster"] = _clean_poster(payload.get("poster"))
    # the admin sees what would actually be loaded, not just the title
    episodes = [str(_key(e)) for e in payload.get("episodes", [])]
    out["episode_urls"] = episodes[:200]
    # Nothing in these addresses ties them to the series: the admin has to look
    out["look"] = any("hanime.tv/" in url.lower() for url in episodes)
    return out


def listing(user_id=None, status=None, limit=200):
    """Requests, newest first; ``user_id`` limits them to one user."""
    refresh()
    sql = "SELECT * FROM homelab_requests"
    where, args = [], []
    if user_id is not None:
        where.append("user_id = ?")
        args.append(user_id)
    if status:
        where.append("status = ?")
        args.append(status)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(int(limit), 1000)))
    with db.session() as conn:
        _ensure(conn)
        rows = conn.execute(sql, args).fetchall()  # nosec B608 - fixed clauses
    return [_public(r) for r in rows]


def decided_for(user_id, days):
    """What an admin decided about this user's requests lately."""
    with db.session() as conn:
        _ensure(conn)
        rows = conn.execute(
            "SELECT id, title, status, reason, decided_at FROM homelab_requests"
            " WHERE user_id = ? AND status != ? AND decided_at >= datetime('now', ?)"
            " AND COALESCE(decided_by, '') != ? ORDER BY decided_at DESC LIMIT 20",
            (user_id, PENDING, f"-{int(days)} days", BY_ITSELF),
        ).fetchall()
    return [dict(row) for row in rows]


def pending_count():
    refresh()
    with db.session() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT COUNT(*) FROM homelab_requests WHERE status = ?", (PENDING,)
        ).fetchone()
    return int(row[0]) if row else 0


def approve(request_id, admin_name, custom_path_id=None, change_path=False, seen=None):
    """Queue an open request. Returns the queue id. Raises RequestError.

    ``seen``: how many episodes the admin was shown. A request can only grow.
    """
    # claim it first: a second admin or a withdrawal in between cannot race
    with db.session() as conn:
        _ensure(conn)
        claimed = conn.execute(
            "UPDATE homelab_requests SET status = ?, decided_at = ?, decided_by = ?"
            " WHERE id = ? AND status = ? AND episodes = COALESCE(?, episodes)",
            (APPROVED, _now(), admin_name, request_id, PENDING, seen),
        ).rowcount
    if not claimed:
        row = get(request_id)
        if row and row["status"] == PENDING:
            raise RequestError(
                "The request has grown since you opened it, have another look"
            )
        raise RequestError(
            "This request was decided already" if get(request_id) else "No such request"
        )
    row = get(request_id)
    data = json.loads(row["payload"])
    if change_path:
        data["custom_path_id"] = custom_path_id
    from .views.api_queue import enqueue_request

    try:
        queue_id = enqueue_request(data, row["username"] or None)
    except Exception:
        with db.session() as conn:
            _ensure(conn)
            conn.execute(
                "UPDATE homelab_requests SET status = ?, decided_at = NULL,"
                " decided_by = NULL WHERE id = ?",
                (PENDING, request_id),
            )
        raise
    with db.session() as conn:
        _ensure(conn)
        conn.execute(
            "UPDATE homelab_requests SET queue_id = ?, payload = ? WHERE id = ?",
            (queue_id, json.dumps(data), request_id),
        )
    return queue_id


def decline(request_id, admin_name, reason=""):
    row = get(request_id)
    if not row:
        raise RequestError("No such request")
    if row["status"] != PENDING:
        raise RequestError("This request was decided already")
    with db.session() as conn:
        _ensure(conn)
        declined = conn.execute(
            "UPDATE homelab_requests SET status = ?, reason = ?, decided_at = ?,"
            " decided_by = ? WHERE id = ? AND status = ?",
            (
                DECLINED,
                (reason or "").strip()[:500],
                _now(),
                admin_name,
                request_id,
                PENDING,
            ),
        ).rowcount
    if not declined:  # another admin approved it in between
        raise RequestError("This request was decided already")


def withdraw(request_id, user_id):
    """A user takes back an own request that nobody decided yet."""
    with db.session() as conn:
        _ensure(conn)
        cur = conn.execute(
            "DELETE FROM homelab_requests WHERE id = ? AND user_id = ? AND status = ?",
            (request_id, user_id, PENDING),
        )
        if not cur.rowcount:
            raise RequestError("Only an open request of your own can be withdrawn")


def refresh():
    """Approved requests follow their queue item.

    A failed one is looked at again: "retry" puts the same queue item back,
    the request then shows it loading again. Episodes moved to a parked item
    (waiting for a captcha) keep the request loading until that one ends.
    """
    with db.session() as conn:
        _ensure(conn)
        # claimed by approve() but never queued (the app was stopped in between)
        conn.execute(
            "UPDATE homelab_requests SET status = ?, decided_at = NULL,"
            " decided_by = NULL WHERE status = ? AND queue_id IS NULL"
            " AND decided_at < datetime('now', '-10 minutes')",
            (PENDING, APPROVED),
        )
        rows = conn.execute(
            "SELECT r.id, r.status AS rstatus, r.queue_id, q.status, q.errors,"
            " (SELECT COUNT(*) FROM download_queue p WHERE p.parked_from = r.queue_id"
            "  AND p.status IN ('queued', 'running')) AS parked"
            " FROM homelab_requests r LEFT JOIN download_queue q ON q.id = r.queue_id"
            " WHERE r.status IN (?, ?) AND r.queue_id IS NOT NULL",
            (APPROVED, FAILED),
        ).fetchall()
        for row in rows:
            state = row["status"]
            if state is None:
                # the item was removed; its end is not known
                new = CLOSED if row["rstatus"] == APPROVED else row["rstatus"]
            elif state in ("queued", "running") or row["parked"]:
                new = APPROVED
            elif state == "completed":
                failed = row["errors"] not in (None, "", "[]")
                new = FAILED if failed else AVAILABLE
            else:  # failed, cancelled
                new = FAILED
            if new != row["rstatus"]:
                conn.execute(
                    "UPDATE homelab_requests SET status = ? WHERE id = ?",
                    (new, row["id"]),
                )


def _may_push(user_id):
    """Asking and withdrawing in turns must not flood the admin's phone."""
    now = time.monotonic()
    with _push_lock:
        sent = [at for at in _pushed.get(user_id, ()) if now - at < 3600]
        allowed = len(sent) < PUSHES_PER_HOUR
        _pushed[user_id] = [*sent, now] if allowed else sent
    return allowed


def _push(event, german, english):
    """Tell the admin, without making the user's request wait for Telegram."""
    import threading

    def send():
        try:
            from . import telegram

            telegram.push(event, german, english)
        except Exception:
            logger.warning("requests: push failed", exc_info=True)

    threading.Thread(target=send, name="request-push", daemon=True).start()


def _base_url():
    from . import telegram

    return telegram.base_url()


def remove(request_id):
    """An admin deletes any request (an open one counts as declined silently)."""
    with db.session() as conn:
        _ensure(conn)
        cur = conn.execute("DELETE FROM homelab_requests WHERE id = ?", (request_id,))
        if not cur.rowcount:
            raise RequestError("No such request")
