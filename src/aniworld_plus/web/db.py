"""SQLite storage for the web UI: users, download queue and custom paths."""

import functools
import json
import os
import random
import re
import secrets
import sqlite3
import time

from werkzeug.security import check_password_hash, generate_password_hash

from ..config import ANIWORLD_CONFIG_DIR
from ..logger import get_logger

logger = get_logger(__name__)

DB_PATH = ANIWORLD_CONFIG_DIR / "aniworld.db"

QUEUE_STATUSES = ("queued", "running", "completed", "failed", "cancelled")


# ---------------------------------------------------------------------------
# Connection handling
# ---------------------------------------------------------------------------
# sqlite locks the whole file on write. Several threads touch the DB (request
# handlers, the queue worker, the discord bot), so every statement retries with
# a backoff instead of blowing up on "database is locked".
def _retry(func, *args, **kwargs):
    delay = 0.1
    for attempt in range(15):
        try:
            return func(*args, **kwargs)
        except sqlite3.OperationalError as exc:
            busy = "locked" in str(exc).lower() or "busy" in str(exc).lower()
            if not busy or attempt == 14:
                raise
            time.sleep(delay + random.uniform(0, 0.05))
            delay = min(delay * 2, 5.0)


class _Cursor(sqlite3.Cursor):
    def execute(self, *args, **kwargs):
        return _retry(super().execute, *args, **kwargs)

    def executemany(self, *args, **kwargs):
        return _retry(super().executemany, *args, **kwargs)


class _Connection(sqlite3.Connection):
    def cursor(self, factory=_Cursor):
        return super().cursor(factory=factory)

    def execute(self, *args, **kwargs):
        return self.cursor().execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self.cursor().executemany(*args, **kwargs)

    def commit(self):
        return _retry(super().commit)


def _create_private(path):
    """Create a missing database file as 0600; SQLite gives its -wal and -shm
    files the same mode. An existing file is left as it is."""
    try:
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        return
    os.close(fd)


def get_db():
    ANIWORLD_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    _create_private(DB_PATH)
    conn = sqlite3.connect(str(DB_PATH), timeout=60.0, factory=_Connection)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=60000;")
    except sqlite3.Error:
        pass
    return conn


class _Session:
    """Context manager that commits on success and always closes."""

    def __enter__(self):
        self.conn = get_db()
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.conn.commit()
        finally:
            self.conn.close()
        return False


def session():
    return _Session()


def _rows(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _row(conn, sql, params=()):
    found = conn.execute(sql, params).fetchone()
    return dict(found) if found else None


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('admin', 'user')),
        auth_method TEXT NOT NULL DEFAULT 'local',
        sso_subject TEXT,
        sso_issuer TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS custom_paths (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        path TEXT NOT NULL,
        default_sites TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS download_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        series_url TEXT NOT NULL,
        episodes TEXT NOT NULL,
        total_episodes INTEGER NOT NULL,
        language TEXT NOT NULL,
        provider TEXT NOT NULL,
        username TEXT,
        status TEXT NOT NULL DEFAULT 'queued'
            CHECK(status IN ('queued','running','completed','failed','cancelled')),
        position INTEGER NOT NULL DEFAULT 0,
        current_episode INTEGER NOT NULL DEFAULT 0,
        current_url TEXT,
        errors TEXT NOT NULL DEFAULT '[]',
        custom_path_id INTEGER,
        source TEXT NOT NULL DEFAULT 'manual',
        captcha_url TEXT,
        discord_user_id TEXT,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        force_cancelled INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        started_at TEXT,
        completed_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS autosync_exclusions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        series_url TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS autosync_state (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS api_keys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        key_hash TEXT NOT NULL UNIQUE,
        prefix TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT 'write' CHECK(scope IN ('read', 'write', 'admin')),
        created_by TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        last_used_at TEXT,
        expires_at TEXT
    )
    """,
    # Completeness-check cache (issue #405). The folder->series match is stable
    # and kept until refreshed; the per-series coverage carries a fetched_at so
    # callers honour a TTL and still pick up newly aired episodes.
    """
    CREATE TABLE IF NOT EXISTS completeness_match_cache (
        folder_key TEXT PRIMARY KEY,
        series_url TEXT NOT NULL,
        matched_title TEXT NOT NULL DEFAULT '',
        matched_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    # Folders the user tied to a series by hand, for names no search finds
    # ("Kono Suba", a German title). Not a cache: clearing the cache keeps them.
    # When AutoSync last filled the gaps of one copy, so a copy whose episodes
    # keep failing is not queued again on every cycle.
    """
    CREATE TABLE IF NOT EXISTS autosync_backfill_attempts (
        series_url TEXT NOT NULL,
        folder TEXT NOT NULL,
        attempted_at TEXT NOT NULL DEFAULT (datetime('now')),
        PRIMARY KEY (series_url, folder)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS library_folder_matches (
        folder_key TEXT PRIMARY KEY,
        series_url TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS completeness_coverage_cache (
        series_url TEXT NOT NULL,
        have_sig TEXT NOT NULL,
        online_total INTEGER NOT NULL,
        missing TEXT NOT NULL DEFAULT '[]',
        fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
        PRIMARY KEY (series_url, have_sig)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS file_health_cache (
        path TEXT PRIMARY KEY,
        size INTEGER NOT NULL,
        mtime REAL NOT NULL,
        duration REAL,
        has_video INTEGER NOT NULL DEFAULT 0,
        has_audio INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        checked_at TEXT NOT NULL DEFAULT (datetime('now'))
    )
    """,
)

# Created after the migrations, since some cover columns that older databases lack.
_INDEXES = (
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_sso_identity ON users (sso_issuer, sso_subject)
    WHERE sso_issuer IS NOT NULL AND sso_subject IS NOT NULL
    """,
    "CREATE INDEX IF NOT EXISTS idx_queue_status ON download_queue (status, position)",
    "CREATE INDEX IF NOT EXISTS idx_api_key_hash ON api_keys (key_hash)",
)

# Columns added after the first release. Older databases get them via ALTER.
_MIGRATIONS = {
    "users": {
        "auth_method": "TEXT NOT NULL DEFAULT 'local'",
        "sso_subject": "TEXT",
        "sso_issuer": "TEXT",
        # downloads of this user skip the request step (like Jellyseerr's
        # "auto-approve" permission); admins never need it
        "auto_approve": "INTEGER NOT NULL DEFAULT 0",
        # sign-ins from before this moment (Unix time) no longer count
        "password_changed_at": "REAL",
        # what this person's download dialog starts with (NULL: as set for all)
        "own_language": "TEXT",
        "own_path_id": "INTEGER",
    },
    "custom_paths": {"default_sites": "TEXT NOT NULL DEFAULT ''"},
    # episodes on disk under numbers the site does not list (NULL: not known yet)
    "completeness_coverage_cache": {"orphans": "TEXT"},
    "download_queue": {
        "position": "INTEGER NOT NULL DEFAULT 0",
        "custom_path_id": "INTEGER",
        "source": "TEXT NOT NULL DEFAULT 'manual'",
        "captcha_url": "TEXT",
        "discord_user_id": "TEXT",
        "cancel_requested": "INTEGER NOT NULL DEFAULT 0",
        "force_cancelled": "INTEGER NOT NULL DEFAULT 0",
        "started_at": "TEXT",
        # Episodes waiting for a captcha nobody solved in time. A
        # parked item stays "queued" but the worker leaves it alone.
        "parked": "INTEGER NOT NULL DEFAULT 0",
        "parked_from": "INTEGER",
        # when it was parked last; the bell shows a re-parked item as new
        "parked_at": "TEXT",
    },
}

_initialized = False


def init_db():
    """Create the schema and run column migrations. Safe to call repeatedly."""
    global _initialized
    if _initialized:
        return
    with session() as conn:
        # Serialize the column checks and schema changes across app instances.
        conn.execute("BEGIN IMMEDIATE")
        for statement in _TABLES:
            conn.execute(statement)
        for table, columns in _MIGRATIONS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for column, spec in columns.items():
                if column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {spec}")
        for statement in _INDEXES:
            conn.execute(statement)
        conn.execute("UPDATE download_queue SET position = id WHERE position = 0")
        _bootstrap_admin(conn)
    _initialized = True


def _bootstrap_admin(conn):
    """Create the configured admin account when there is no admin."""
    username = os.environ.get("ANIWORLD_WEB_ADMIN_USER", "").strip()
    password = os.environ.get("ANIWORLD_WEB_ADMIN_PASS", "").strip()
    if username and password and _admin_count(conn) == 0:
        _insert_user(conn, username, password, role="admin")
        logger.info("Created admin user '%s' from environment", username)


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
def has_any_admin():
    with session() as conn:
        return _admin_count(conn) > 0


def _insert_user(conn, username, password, role):
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role),
    )
    return cur.lastrowid


def create_user(username, password, role="user"):
    with session() as conn:
        return _insert_user(conn, username, password, role)


@functools.cache
def _dummy_password_hash():
    return generate_password_hash(secrets.token_hex(16))


def verify_user(username, password):
    with session() as conn:
        user = _row(
            conn,
            "SELECT * FROM users WHERE username = ? AND auth_method = 'local'",
            (username,),
        )
    if not user:
        # Hash anyway so the response time does not reveal which usernames exist
        check_password_hash(_dummy_password_hash(), password)
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return {"id": user["id"], "username": user["username"], "role": user["role"]}


def find_or_create_sso_user(
    subject,
    issuer,
    username,
    admin_user=None,
    admin_subject=None,
    provider_name=None,
):
    """Look up an SSO identity, creating the account on first login."""
    is_admin = bool(
        (admin_subject and admin_subject == subject)
        or (admin_user and admin_user == (provider_name or username))
    )
    with session() as conn:
        user = _row(
            conn,
            "SELECT * FROM users WHERE sso_issuer = ? AND sso_subject = ?",
            (issuer, subject),
        )
        if user:
            if is_admin and user["role"] != "admin":
                conn.execute(
                    "UPDATE users SET role = 'admin' WHERE id = ?", (user["id"],)
                )
                user["role"] = "admin"
            return {
                "id": user["id"],
                "username": user["username"],
                "role": user["role"],
            }

        # First login: make sure the display name does not collide.
        name = username
        suffix = 1
        while _row(conn, "SELECT id FROM users WHERE username = ?", (name,)):
            suffix += 1
            name = f"{username}-{suffix}"

        role = "admin" if is_admin or not has_any_admin() else "user"
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, role, auth_method, sso_subject, sso_issuer) "
            "VALUES (?, '', ?, 'sso', ?, ?)",
            (name, role, subject, issuer),
        )
        return {"id": cur.lastrowid, "username": name, "role": role}


def get_user(user_id):
    with session() as conn:
        return _row(
            conn,
            "SELECT id, username, role, auth_method, auto_approve, password_changed_at"
            " FROM users WHERE id = ?",
            (user_id,),
        )


def list_users():
    with session() as conn:
        return _rows(
            conn,
            "SELECT id, username, role, auth_method, auto_approve, created_at"
            " FROM users ORDER BY id",
        )


def count_admins():
    with session() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin'"
        ).fetchone()[0]


def local_user_exists(username):
    with session() as conn:
        return bool(
            _row(
                conn,
                "SELECT id FROM users WHERE username = ? AND auth_method = 'local'",
                (username,),
            )
        )


def set_auto_approve(user_id, enabled):
    with session() as conn:
        cur = conn.execute(
            "UPDATE users SET auto_approve = ? WHERE id = ?",
            (1 if enabled else 0, user_id),
        )
        return cur.rowcount > 0


def delete_user(user_id):
    with session() as conn:
        user = _row(conn, "SELECT role, username FROM users WHERE id = ?", (user_id,))
        if not user:
            return False, "User not found"
        if user["role"] == "admin" and _last_admin(conn):
            return False, "Cannot delete the last admin"
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        # A later account with the same name must not own these downloads
        conn.execute(
            "UPDATE download_queue SET username = NULL WHERE username = ?",
            (user["username"],),
        )
    return True, None


def set_password(user_id, password):
    """Give a local account a new password; its other sign-ins end with that."""
    with session() as conn:
        return bool(
            conn.execute(
                "UPDATE users SET password_hash = ?, password_changed_at = ?"
                " WHERE id = ? AND auth_method = 'local'",
                (generate_password_hash(password), time.time(), user_id),
            ).rowcount
        )


def get_own_defaults(user_id):
    """What this person's download dialog starts with; None as set for all."""
    with session() as conn:
        found = _row(
            conn,
            "SELECT own_language AS language, own_path_id AS path_id"
            " FROM users WHERE id = ?",
            (user_id,),
        )
    return found or {"language": None, "path_id": None}


def set_own_defaults(user_id, language, path_id):
    with session() as conn:
        conn.execute(
            "UPDATE users SET own_language = ?, own_path_id = ? WHERE id = ?",
            (language, path_id, user_id),
        )


def update_user_role(user_id, role):
    if role not in ("admin", "user"):
        return False, "Invalid role"
    with session() as conn:
        user = _row(conn, "SELECT role FROM users WHERE id = ?", (user_id,))
        if not user:
            return False, "User not found"
        if user["role"] == "admin" and role != "admin" and _last_admin(conn):
            return False, "Cannot demote the last admin"
        conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
    return True, None


def _last_admin(conn):
    return _admin_count(conn) <= 1


def _admin_count(conn):
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM users WHERE role = 'admin'"
    ).fetchone()
    return row["n"]


# ---------------------------------------------------------------------------
# Custom paths
# ---------------------------------------------------------------------------
def get_custom_paths():
    with session() as conn:
        return _rows(conn, "SELECT * FROM custom_paths ORDER BY name COLLATE NOCASE")


def get_custom_path(path_id):
    if not path_id:
        return None
    with session() as conn:
        return _row(conn, "SELECT * FROM custom_paths WHERE id = ?", (path_id,))


def add_custom_path(name, path, default_sites=""):
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO custom_paths (name, path, default_sites) VALUES (?, ?, ?)",
            (name, path, default_sites),
        )
        return cur.lastrowid


def update_custom_path(path_id, name=None, path=None, default_sites=None):
    fields = {"name": name, "path": path, "default_sites": default_sites}
    fields = {k: v for k, v in fields.items() if v is not None}
    if not fields:
        return
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with session() as conn:
        conn.execute(
            f"UPDATE custom_paths SET {assignments} WHERE id = ?",
            (*fields.values(), path_id),
        )


def remove_custom_path(path_id):
    with session() as conn:
        conn.execute("DELETE FROM custom_paths WHERE id = ?", (path_id,))


# ---------------------------------------------------------------------------
# Download queue
# ---------------------------------------------------------------------------
def active_episode_urls(series_url, language=None, custom_path_id=None):
    """Normalized episode URLs of this copy of a series that are queued or running.

    A copy is series + language + target library, like is_copy_queued_or_running:
    the same episode in another language or library is a different download.
    """
    from ..providers import normalize_url

    target = normalize_url(series_url or "")
    if not target:
        return set()
    with session() as conn:
        rows = conn.execute(
            "SELECT series_url, language, custom_path_id, episodes FROM download_queue "
            "WHERE status IN ('queued', 'running')"
        ).fetchall()
    urls = set()
    for row in rows:
        if normalize_url(row[0] or "") != target:
            continue
        if language is not None and row[1] != language:
            continue
        if row[2] != custom_path_id:
            continue
        try:
            items = json.loads(row[3] or "[]")
        except ValueError:
            continue
        for item in items:
            url = item.get("url") if isinstance(item, dict) else item
            if isinstance(url, str) and url:
                urls.add(normalize_url(url))
    return urls


def episode_queue_states(series_url, custom_path_id=None):
    """{normalized episode URL: "downloading" | "queued"} for one copy of a series.

    Any language counts: the series page only asks "is this already on its
    way". "downloading" is the episode a running item is on right now.
    """
    from ..providers import normalize_url

    target = normalize_url(series_url or "")
    if not target:
        return {}
    with session() as conn:
        rows = conn.execute(
            "SELECT series_url, custom_path_id, episodes, status, current_url "
            "FROM download_queue WHERE status IN ('queued', 'running')"
        ).fetchall()
    states = {}
    for row in rows:
        if normalize_url(row[0] or "") != target or row[1] != custom_path_id:
            continue
        try:
            items = json.loads(row[2] or "[]")
        except ValueError:
            continue
        current = normalize_url(row[4] or "") if row[3] == "running" else ""
        for item in items:
            url = item.get("url") if isinstance(item, dict) else item
            if not isinstance(url, str) or not url:
                continue
            url = normalize_url(url)
            if current and url == current:
                states[url] = "downloading"
            else:
                states.setdefault(url, "queued")
    return states


def add_to_queue(
    title,
    series_url,
    episodes,
    language,
    provider,
    username=None,
    custom_path_id=None,
    source="manual",
    discord_user_id=None,
):
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO download_queue "
            "(title, series_url, episodes, total_episodes, language, provider, username, "
            " custom_path_id, source, discord_user_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                title,
                series_url,
                json.dumps(episodes),
                len(episodes),
                language,
                provider,
                username,
                custom_path_id,
                source,
                discord_user_id,
            ),
        )
        queue_id = cur.lastrowid
        # position starts as the row id so new items land at the back
        conn.execute(
            "UPDATE download_queue SET position = ? WHERE id = ?", (queue_id, queue_id)
        )
        return queue_id


def add_repair_to_queue(
    title, series_url, episodes, language, provider, custom_path_id
):
    """Queue episodes that replace broken files (#22).

    Several files of one copy go into one waiting item instead of one item
    each, and that item waits right behind what is downloading: it was asked
    for by hand and should not hide at the end of a long queue.
    """
    with session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _row(
            conn,
            "SELECT id, episodes FROM download_queue WHERE status = 'queued' "
            "AND parked = 0 AND source = 'repair' AND series_url = ? AND language = ? "
            "AND custom_path_id IS ? ORDER BY id DESC LIMIT 1",
            (series_url, language, custom_path_id),
        )
        if row:
            try:
                current = json.loads(row["episodes"] or "[]")
            except ValueError:
                current = []
            merged = current + [url for url in episodes if url not in current]
            conn.execute(
                "UPDATE download_queue SET episodes = ?, total_episodes = ? WHERE id = ?",
                (json.dumps(merged), len(merged), row["id"]),
            )
            return row["id"]
        first = _row(
            conn,
            "SELECT MIN(position) AS p FROM download_queue WHERE status = 'queued'",
            (),
        )
        cur = conn.execute(
            "INSERT INTO download_queue "
            "(title, series_url, episodes, total_episodes, language, provider, "
            " custom_path_id, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'repair')",
            (
                title,
                series_url,
                json.dumps(list(episodes)),
                len(episodes),
                language,
                provider,
                custom_path_id,
            ),
        )
        queue_id = cur.lastrowid
        position = (first["p"] - 1) if first and first["p"] is not None else queue_id
        conn.execute(
            "UPDATE download_queue SET position = ? WHERE id = ?", (position, queue_id)
        )
        return queue_id


# How long the item has been downloading, NULL until it starts. Both timestamps
# come from sqlite, so this stays right no matter what clock the browser has.
# strftime('%s') gives whole seconds, julianday would be a float that rounds down.
_DURATION_SQL = (
    "CASE WHEN started_at IS NULL THEN NULL ELSE MAX(0, "
    "CAST(strftime('%s', COALESCE(completed_at, 'now')) AS INTEGER) - "
    "CAST(strftime('%s', started_at) AS INTEGER)) END AS duration_seconds"
)


# What is downloading right now goes on top and stays there. Then what is
# waiting, in the order it will be worked through, so moving items still makes
# sense. Everything that is done sits underneath, newest first, because that is
# the one you just watched finish.
_QUEUE_ORDER = (
    "ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END, "
    "CASE WHEN status IN ('running', 'queued') THEN position END ASC, "
    "completed_at DESC, id DESC"
)


# The queue page groups by what needs doing, so failures sit right
# under the waiting downloads instead of somewhere among the finished ones.
_QUEUE_SMART = (
    "ORDER BY CASE WHEN status = 'running' THEN 0 "
    "WHEN status = 'queued' AND parked = 0 THEN 1 "
    "WHEN status = 'failed' OR (status = 'queued' AND parked = 1) OR (status = 'completed' AND COALESCE(errors, '') NOT IN ('', '[]')) THEN 2 ELSE 3 END, "
    "CASE WHEN status IN ('running', 'queued') THEN position END ASC, "
    "completed_at DESC, id DESC"
)


def get_queue():
    with session() as conn:
        return _rows(
            conn,
            f"SELECT *, {_DURATION_SQL} FROM download_queue {_QUEUE_ORDER}",
        )


# Sort orders the queue page offers. "smart" is the default the list has always
# used; the rest are plain and always tiebreak on id so paging cannot repeat or
# drop a row when two rows share a timestamp.
_QUEUE_SORTS = {
    "smart": _QUEUE_SMART,
    "newest": "ORDER BY created_at DESC, id DESC",
    "oldest": "ORDER BY created_at ASC, id ASC",
    "title": "ORDER BY title COLLATE NOCASE ASC, id ASC",
}

# Filters that are not a single status value.
_STATUS_GROUPS = {
    "active": ("queued", "running"),
    "finished": ("completed", "failed", "cancelled"),
}

# Everything except `episodes`, which is a JSON blob of every episode URL in the
# item. The list never shows it and it is by far the biggest column, so the page
# asks for the row without it.
_QUEUE_SLIM_COLUMNS = (
    "id, title, series_url, total_episodes, language, provider, username, status, "
    "position, current_episode, current_url, errors, custom_path_id, source, "
    "captcha_url, discord_user_id, cancel_requested, force_cancelled, "
    "created_at, started_at, completed_at, parked, parked_from"
)


def _queue_filter(status=None, search=None):
    """WHERE clause and params shared by the page query and its count."""
    clauses = []
    params = []

    if status == "failed":
        # "Completed" with failed episodes and parked captcha
        # episodes need a hand too
        clauses.append(
            "(status = 'failed' OR (status = 'queued' AND parked = 1) OR (status = 'completed' AND COALESCE(errors, '') NOT IN ('', '[]')))"
        )
    elif status in ("queued", "active"):
        wanted = _STATUS_GROUPS.get(status, (status,))
        clauses.append(
            f"(status IN ({','.join('?' * len(wanted))}) AND NOT (status = 'queued' AND parked = 1))"
        )
        params.extend(wanted)
    elif status == "completed":
        clauses.append(
            "(status = 'completed' AND NOT (status = 'completed' AND COALESCE(errors, '') NOT IN ('', '[]')))"
        )
    elif status:
        wanted = _STATUS_GROUPS.get(status, (status,))
        clauses.append(f"status IN ({','.join('?' * len(wanted))})")
        params.extend(wanted)

    if search:
        clauses.append("title LIKE ? ESCAPE '\\'")
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{escaped}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


# The most rows one page may hold; the view reports this cap back to the pager.
QUEUE_PAGE_MAX = 200


def get_queue_page(status=None, search=None, sort="smart", limit=25, offset=0):
    """One page of the queue, plus how many rows the filter matches in total.

    The total is what the pager needs to know how many pages there are, and it
    has to be counted under the same filter, not the whole table.
    """
    order = _QUEUE_SORTS.get(sort or "smart", _QUEUE_ORDER)
    where, params = _queue_filter(status, search)
    limit = max(1, min(int(limit), QUEUE_PAGE_MAX))
    offset = max(0, int(offset))

    with session() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS n FROM download_queue {where}", params
        ).fetchone()["n"]
        items = _rows(
            conn,
            f"SELECT {_QUEUE_SLIM_COLUMNS}, {_DURATION_SQL} FROM download_queue "
            f"{where} {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
    return items, total


def queue_counts():
    """How many rows sit in each status, for the nav badge and the filter chips."""
    with session() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM download_queue GROUP BY status"
        ).fetchall()
        partial = conn.execute(
            "SELECT COUNT(*) FROM download_queue WHERE (status = 'completed' AND COALESCE(errors, '') NOT IN ('', '[]'))"
        ).fetchone()[0]

        parked = conn.execute(
            "SELECT COUNT(*) FROM download_queue WHERE (status = 'queued' AND parked = 1)"
        ).fetchone()[0]

    counts = {status: 0 for status in QUEUE_STATUSES}
    for row in rows:
        counts[row["status"]] = row["n"]
    counts["completed"] -= partial
    counts["queued"] -= parked
    counts["failed"] += partial + parked
    counts["parked"] = parked
    counts["active"] = counts["queued"] + counts["running"]
    # parked items show under "failed" (they need a hand) but are not finished
    counts["finished"] = (
        counts["completed"] + counts["failed"] + counts["cancelled"] - counts["parked"]
    )
    counts["all"] = counts["active"] + counts["finished"] + counts["parked"]
    return counts


def episode_url_active(url):
    """Whether any queued or running item still holds this episode."""
    from ..providers import normalize_url

    target = normalize_url(url or "")
    if not target:
        return False
    with session() as conn:
        rows = conn.execute(
            "SELECT episodes FROM download_queue WHERE status IN ('queued', 'running')"
        ).fetchall()
    for row in rows:
        try:
            items = json.loads(row[0] or "[]")
        except ValueError:
            continue
        for entry in items if isinstance(items, list) else []:
            entry_url = entry.get("url") if isinstance(entry, dict) else entry
            if normalize_url(str(entry_url or "")) == target:
                return True
    return False


def is_series_queued_or_running(series_url):
    """Stops AutoSync queueing a series that is still working through the queue."""
    with session() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM download_queue "
            "WHERE series_url = ? AND status IN ('queued','running') AND parked = 0",
            (series_url,),
        ).fetchone()
        return row["n"] > 0


def is_copy_queued_or_running(series_url, language, custom_path_id=None):
    """Same, but for one copy of a series rather than the series as a whole.

    Someone can hold the same show twice, in two languages or two libraries, and
    each copy is downloaded separately. Blocking on the series alone would let
    the first copy queued in a run silence every other copy of it.
    """
    with session() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM download_queue "
            "WHERE series_url = ? AND language = ? "
            "AND custom_path_id IS ? AND status IN ('queued','running') AND parked = 0",
            (series_url, language, custom_path_id),
        ).fetchone()
        return row["n"] > 0


def get_queue_item(queue_id):
    with session() as conn:
        return _row(conn, "SELECT * FROM download_queue WHERE id = ?", (queue_id,))


def get_running():
    with session() as conn:
        return _row(
            conn, "SELECT * FROM download_queue WHERE status = 'running' LIMIT 1"
        )


def get_next_queued():
    with session() as conn:
        return _row(
            conn,
            "SELECT * FROM download_queue WHERE status = 'queued' AND parked = 0 "
            "ORDER BY position ASC, id ASC LIMIT 1",
        )


def set_queue_status(queue_id, status):
    if status not in QUEUE_STATUSES:
        raise ValueError(f"Invalid queue status: {status}")
    done = status in ("completed", "failed", "cancelled")
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = ?, "
            "started_at = CASE WHEN ? THEN datetime('now') ELSE started_at END, "
            "completed_at = CASE WHEN ? THEN datetime('now') ELSE completed_at END "
            "WHERE id = ?",
            (status, 1 if status == "running" else 0, 1 if done else 0, queue_id),
        )


def update_queue_progress(queue_id, current_episode, current_url):
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET current_episode = ?, current_url = ? WHERE id = ?",
            (current_episode, current_url, queue_id),
        )


def update_queue_errors(queue_id, errors):
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET errors = ? WHERE id = ?",
            (json.dumps(errors), queue_id),
        )


def cancel_queue_item(queue_id, force=False):
    """Ask a download to stop.

    A running item keeps its status until the worker actually stops, so the
    episode being written finishes first. Force sets the flag the downloader
    polls, which kills ffmpeg mid episode. Nothing is running for a queued
    item, so that one is cancelled straight away.
    """
    with session() as conn:
        item = _row(
            conn,
            "SELECT status, cancel_requested FROM download_queue WHERE id = ?",
            (queue_id,),
        )
        if not item:
            return False, "Item not found"
        if item["status"] not in ("queued", "running"):
            return False, "Only queued or running items can be cancelled"

        if item["status"] == "queued":
            conn.execute(
                "UPDATE download_queue SET status = 'cancelled', cancel_requested = 1, "
                "parked = 0, force_cancelled = ?, completed_at = datetime('now') "
                "WHERE id = ?",
                (1 if force else 0, queue_id),
            )
        elif force:
            # Marked cancelled right away so it cannot sit in limbo when the
            # worker is stuck somewhere that never reads the flag. The flag
            # still kills ffmpeg, and the worker setting it again is harmless.
            conn.execute(
                "UPDATE download_queue SET status = 'cancelled', cancel_requested = 1, "
                "force_cancelled = 1, completed_at = datetime('now') WHERE id = ?",
                (queue_id,),
            )
        else:
            conn.execute(
                "UPDATE download_queue SET cancel_requested = 1 WHERE id = ?",
                (queue_id,),
            )
    return True, None


def is_queue_force_cancelled(queue_id):
    """Polled from the ffmpeg progress loop so a force cancel lands mid episode.

    A row that vanished counts as force cancelled: nobody may keep writing
    files for a queue item that is no longer visible anywhere.
    """
    with session() as conn:
        row = _row(
            conn,
            "SELECT force_cancelled FROM download_queue WHERE id = ?",
            (queue_id,),
        )
    return bool(row is None or row["force_cancelled"])


def cancel_flags(queue_id):
    """Return (cancelled, force) for the running worker to poll.

    A vanished row reads as a forced cancel, see is_queue_force_cancelled.
    """
    with session() as conn:
        item = _row(
            conn,
            "SELECT cancel_requested, force_cancelled FROM download_queue WHERE id = ?",
            (queue_id,),
        )
    if not item:
        return True, True
    return bool(item["cancel_requested"]), bool(item["force_cancelled"])


_STILL_STOPPING = "The download is still stopping. Try again in a moment."


def _worker_item_id():
    """The queue item the worker thread of this process is working on."""
    from . import worker

    return worker.current_item_id


def requeue_item(queue_id):
    if _worker_item_id() == queue_id:
        return False
    with session() as conn:
        item = _row(conn, "SELECT status FROM download_queue WHERE id = ?", (queue_id,))
        if not item or item["status"] not in ("failed", "cancelled"):
            return False
        conn.execute(
            "UPDATE download_queue SET status = 'queued', errors = '[]', "
            "current_episode = 0, current_url = NULL, started_at = NULL, "
            "completed_at = NULL, cancel_requested = 0, force_cancelled = 0, "
            "captcha_url = NULL, parked = 0 WHERE id = ?",
            (queue_id,),
        )
    return True


def parked_items():
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM download_queue WHERE status = 'queued' AND parked = 1 "
            "ORDER BY position, id"
        ).fetchall()
    return [dict(row) for row in rows]


def claim_parked(queue_id):
    """Run a parked item. It stays marked as parked: after a crash it waits
    on instead of opening its captcha. False if it is gone or taken."""
    with session() as conn:
        cur = conn.execute(
            "UPDATE download_queue SET status = 'running', "
            "started_at = datetime('now') "
            "WHERE id = ? AND status = 'queued' AND parked = 1",
            (queue_id,),
        )
        return cur.rowcount > 0


def clear_parked(queue_id):
    with session() as conn:
        conn.execute("UPDATE download_queue SET parked = 0 WHERE id = ?", (queue_id,))


def park_episodes(item, entries, whole_item=False):
    """Set episodes aside that wait for a captcha nobody solved.

    With ``whole_item`` the item itself becomes the parked one (nothing else
    in it was downloaded). Otherwise a new parked item is created and the
    original keeps the rest. Returns the id of the parked item.
    An item parked before keeps its time, the bell does not report it again.
    """
    if whole_item:
        with session() as conn:
            conn.execute(
                "UPDATE download_queue SET status = 'queued', parked = 1, "
                "parked_at = CASE WHEN parked = 1 THEN parked_at "
                "ELSE datetime('now') END, "
                "episodes = ?, total_episodes = ?, errors = '[]', "
                "current_episode = 0, current_url = NULL, started_at = NULL, "
                "completed_at = NULL, captcha_url = NULL WHERE id = ?",
                (json.dumps(entries), len(entries), item["id"]),
            )
        return item["id"]
    parked_id = add_to_queue(
        title=item["title"],
        series_url=item.get("series_url") or "",
        episodes=entries,
        language=item["language"],
        provider=item["provider"],
        username=item.get("username"),
        custom_path_id=item.get("custom_path_id"),
        source=item.get("source") or "manual",
        discord_user_id=item.get("discord_user_id"),
    )
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET parked = 1, parked_from = ?, "
            "parked_at = datetime('now') WHERE id = ?",
            (item["id"], parked_id),
        )
    return parked_id


def shrink_queue_item(queue_id, entries):
    """The item keeps only these episodes (the rest was parked)."""
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET episodes = ?, total_episodes = ? WHERE id = ?",
            (json.dumps(entries), len(entries), queue_id),
        )


def unpark_item(queue_id):
    """A parked item goes to the front of the queue. False if it is
    not parked (any more)."""
    with session() as conn:
        row = conn.execute(
            "SELECT MIN(position) FROM download_queue WHERE status = 'queued'"
        ).fetchone()
        front = (row[0] if row and row[0] is not None else 1) - 1
        cur = conn.execute(
            "UPDATE download_queue SET parked = 0, position = ? "
            "WHERE id = ? AND status = 'queued' AND parked = 1",
            (front, queue_id),
        )
        return cur.rowcount > 0


def failed_items(days):
    """Finished items of the last ``days`` days with episodes that failed."""
    with session() as conn:
        rows = conn.execute(
            "SELECT id, series_url, language, custom_path_id, source, errors "
            "FROM download_queue WHERE status IN ('completed', 'failed') "
            "AND COALESCE(errors, '[]') NOT IN ('', '[]') AND parked = 0 "
            "AND completed_at >= datetime('now', ?) ORDER BY position, id",
            (f"-{int(days)} days",),
        ).fetchall()
    return [dict(row) for row in rows]


def requeue_failed_episodes(queue_id):
    """Re-queue only the episodes that failed in a finished item.

    Only a "completed" item ran through every episode, so only there the
    failures are the whole rest. A failed or cancelled item may have stopped
    part way (disk full, crash, cancel): it goes back whole, episodes already
    on disk are skipped anyway. Returns how many episodes were queued.
    """
    if _worker_item_id() == queue_id:
        return 0
    with session() as conn:
        item = _row(
            conn,
            "SELECT status, episodes, errors FROM download_queue WHERE id = ?",
            (queue_id,),
        )
        if not item or item["status"] not in ("completed", "failed", "cancelled"):
            return 0
        try:
            errors = json.loads(item["errors"] or "[]")
            episodes = json.loads(item["episodes"] or "[]")
        except ValueError:
            return 0
        if item["status"] == "completed":
            failed_urls = {
                str(e.get("url") or "").strip() for e in errors if isinstance(e, dict)
            }
            retry = [
                e
                for e in episodes
                if str((e.get("url") if isinstance(e, dict) else e) or "").strip()
                in failed_urls
            ]
        else:
            retry = episodes
        if not retry:
            return 0
        conn.execute(
            "UPDATE download_queue SET status = 'queued', episodes = ?, "
            "total_episodes = ?, errors = '[]', current_episode = 0, "
            "current_url = NULL, started_at = NULL, completed_at = NULL, "
            "cancel_requested = 0, force_cancelled = 0, captcha_url = NULL, "
            "parked = 0 WHERE id = ?",
            (json.dumps(retry), len(retry), queue_id),
        )
    return len(retry)


def remove_from_queue(queue_id):
    with session() as conn:
        item = _row(conn, "SELECT status FROM download_queue WHERE id = ?", (queue_id,))
        if not item:
            return False, "Item not found"
        if item["status"] == "running":
            return False, "Cancel the item before removing it"
        # A force cancel marks the row cancelled before the worker has let go
        if _worker_item_id() == queue_id:
            return False, _STILL_STOPPING
        conn.execute("DELETE FROM download_queue WHERE id = ?", (queue_id,))
    return True, None


def move_queue_item(queue_id, direction):
    """Swap a queued item with its neighbour so users can reorder the queue."""
    if direction not in ("up", "down"):
        return False, "direction must be 'up' or 'down'"
    with session() as conn:
        item = _row(
            conn,
            "SELECT id, position, status FROM download_queue WHERE id = ?",
            (queue_id,),
        )
        if not item:
            return False, "Item not found"
        if item["status"] != "queued":
            return False, "Only queued items can be moved"

        comparison, order = ("<", "DESC") if direction == "up" else (">", "ASC")
        neighbour = _row(
            conn,
            f"SELECT id, position FROM download_queue WHERE status = 'queued' "
            f"AND parked = 0 "
            f"AND position {comparison} ? ORDER BY position {order} LIMIT 1",
            (item["position"],),
        )
        if not neighbour:
            return False, "Already at the end of the queue"

        conn.execute(
            "UPDATE download_queue SET position = ? WHERE id = ?",
            (neighbour["position"], item["id"]),
        )
        conn.execute(
            "UPDATE download_queue SET position = ? WHERE id = ?",
            (item["position"], neighbour["id"]),
        )
    return True, None


def clear_completed():
    """Remove finished items, except the one the worker is still stopping."""
    busy = _worker_item_id()
    with session() as conn:
        conn.execute(
            "DELETE FROM download_queue WHERE status IN ('completed','failed','cancelled') "
            "AND id IS NOT ?",
            (busy,),
        )


def reset_stale_running():
    """Requeue items left 'running' by a previous process that died."""
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = 'queued', captcha_url = NULL, "
            "started_at = NULL, cancel_requested = 0, force_cancelled = 0 "
            "WHERE status = 'running'"
        )
        conn.execute("UPDATE download_queue SET captcha_url = NULL")


def set_captcha_url(queue_id, url):
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET captcha_url = ? WHERE id = ?", (url, queue_id)
        )


def clear_captcha_url(queue_id):
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET captcha_url = NULL WHERE id = ?", (queue_id,)
        )


# ---------------------------------------------------------------------------
# AutoSync
# ---------------------------------------------------------------------------
def get_autosync_exclusions():
    with session() as conn:
        return _rows(
            conn, "SELECT * FROM autosync_exclusions ORDER BY title COLLATE NOCASE"
        )


def _excl_norm(url):
    # One spelling for every exclusion (s.to /serie/stream/… vs /serie/…)
    from ..providers import normalize_url

    try:
        return normalize_url(url or "")
    except Exception:  # pragma: no cover - keep odd values as they are
        return url


def excluded_series_urls():
    with session() as conn:
        rows = conn.execute("SELECT series_url FROM autosync_exclusions").fetchall()
        return {_excl_norm(row["series_url"]) for row in rows}


def is_autosync_excluded(series_url):
    return _excl_norm(series_url) in excluded_series_urls()


def add_autosync_exclusion(series_url, title=""):
    with session() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO autosync_exclusions (series_url, title) VALUES (?, ?)",
            (_excl_norm(series_url), title),
        )


def remove_autosync_exclusion(series_url=None, exclusion_id=None):
    with session() as conn:
        if exclusion_id is not None:
            conn.execute(
                "DELETE FROM autosync_exclusions WHERE id = ?", (exclusion_id,)
            )
        elif series_url is not None:
            target = _excl_norm(series_url)
            for row in conn.execute(
                "SELECT id, series_url FROM autosync_exclusions"
            ).fetchall():
                if _excl_norm(row["series_url"]) == target:
                    conn.execute(
                        "DELETE FROM autosync_exclusions WHERE id = ?", (row["id"],)
                    )


def get_autosync_state():
    with session() as conn:
        rows = conn.execute("SELECT key, value FROM autosync_state").fetchall()
        return {row["key"]: row["value"] for row in rows}


def set_autosync_state(**values):
    with session() as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO autosync_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, None if value is None else str(value)),
            )


# ---------------------------------------------------------------------------
# API keys
# ---------------------------------------------------------------------------
# Only the hash is stored, so a leaked database does not hand out working keys.
def create_api_key(name, key_hash, prefix, scope, created_by=None, expires_days=None):
    # Expiry is computed by sqlite so it matches the datetime('now') check below
    offset = f"+{int(expires_days)} days" if expires_days else None
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO api_keys (name, key_hash, prefix, scope, created_by, expires_at) "
            "VALUES (?, ?, ?, ?, ?, "
            "CASE WHEN ? IS NULL THEN NULL ELSE datetime('now', ?) END)",
            (name, key_hash, prefix, scope, created_by, offset, offset),
        )
        return cur.lastrowid


def list_api_keys():
    with session() as conn:
        return _rows(
            conn,
            "SELECT id, name, prefix, scope, created_by, created_at, last_used_at, "
            "expires_at, (expires_at IS NOT NULL AND expires_at <= datetime('now')) "
            "AS expired FROM api_keys ORDER BY id",
        )


def verify_api_key(key_hash):
    with session() as conn:
        return _row(
            conn,
            "SELECT id, name, scope FROM api_keys WHERE key_hash = ? "
            "AND (expires_at IS NULL OR expires_at > datetime('now'))",
            (key_hash,),
        )


def touch_api_key(key_id):
    """Record usage. Runs on every API call, so it writes once a minute at most."""
    with session() as conn:
        conn.execute(
            "UPDATE api_keys SET last_used_at = datetime('now') WHERE id = ? AND "
            "(last_used_at IS NULL OR last_used_at < datetime('now', '-60 seconds'))",
            (key_id,),
        )


def delete_api_key(key_id):
    with session() as conn:
        cur = conn.execute("DELETE FROM api_keys WHERE id = ?", (key_id,))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Completeness-check cache (issue #405)
# ---------------------------------------------------------------------------
# A series' local-file signature changes when an episode is downloaded, leaving
# the old row behind. Those rows are pruned once they are this old; a shorter
# window must not evict the signatures of a series' sibling folders (one per
# language, with language separation) that are all written fresh in one run.
_COVERAGE_RETENTION_SECONDS = 30 * 24 * 60 * 60


def completeness_match_urls():
    """{cache key: series URL} of every match the completeness check found."""
    with session() as conn:
        rows = conn.execute(
            "SELECT folder_key, series_url FROM completeness_match_cache "
            "WHERE series_url != ''"
        ).fetchall()
        return {row["folder_key"]: row["series_url"] for row in rows}


def completeness_cached_match(folder_key):
    """Stored (series_url, matched_title) for a folder, or None.

    No expiry: a series does not move, so the folder->URL match is kept until a
    refreshing run overwrites it.
    """
    with session() as conn:
        return _row(
            conn,
            "SELECT series_url, matched_title FROM completeness_match_cache "
            "WHERE folder_key = ? AND series_url != ''",
            (folder_key,),
        )


def completeness_recent_miss(folder_key, max_age_seconds):
    """True when a search for this folder found nothing less than max_age ago.

    A miss is stored as a match row with an empty series_url, so a folder no
    search finds is not searched again on every run.
    """
    with session() as conn:
        row = _row(
            conn,
            "SELECT 1 AS hit FROM completeness_match_cache "
            "WHERE folder_key = ? AND series_url = '' "
            "AND matched_at >= datetime('now', ?)",
            (folder_key, f"-{int(max_age_seconds)} seconds"),
        )
    return bool(row)


def completeness_store_match(folder_key, series_url, matched_title):
    with session() as conn:
        conn.execute(
            "INSERT INTO completeness_match_cache "
            "(folder_key, series_url, matched_title, matched_at) "
            "VALUES (?, ?, ?, datetime('now')) "
            "ON CONFLICT(folder_key) DO UPDATE SET "
            "series_url = excluded.series_url, "
            "matched_title = excluded.matched_title, "
            "matched_at = excluded.matched_at",
            (folder_key, series_url, matched_title or ""),
        )


def completeness_store_miss(folder_key):
    """Remember that no search found this folder, without ever replacing a hit.

    A refreshing run whose search comes back empty (a throttled site answering
    with an empty page) must not wipe a match that was right before.
    """
    with session() as conn:
        conn.execute(
            "INSERT INTO completeness_match_cache "
            "(folder_key, series_url, matched_title, matched_at) "
            "VALUES (?, '', '', datetime('now')) "
            "ON CONFLICT(folder_key) DO UPDATE SET matched_at = excluded.matched_at "
            "WHERE completeness_match_cache.series_url = ''",
            (folder_key,),
        )


def completeness_cached_coverage(series_url, have_sig, max_age_seconds):
    """Stored (online_total, missing list) for a series and local-file signature.

    None on a miss, when the signature differs (something was downloaded since),
    or when the row is older than ``max_age_seconds`` (``None`` never expires).
    """
    with session() as conn:
        row = _row(
            conn,
            "SELECT online_total, missing, orphans, "
            "CAST(strftime('%s','now') - strftime('%s', fetched_at) AS INTEGER) AS age "
            "FROM completeness_coverage_cache WHERE series_url = ? AND have_sig = ?",
            (series_url, have_sig),
        )
    if not row or row.get("age") is None:
        return None
    if max_age_seconds is not None and row["age"] > max_age_seconds:
        return None
    try:
        orphans = json.loads(row["orphans"]) if row.get("orphans") else None
        return row["online_total"], json.loads(row["missing"]), orphans
    except (TypeError, ValueError):
        return None


def completeness_store_coverage(
    series_url, have_sig, online_total, missing, orphans=None
):
    with session() as conn:
        conn.execute(
            "INSERT INTO completeness_coverage_cache "
            "(series_url, have_sig, online_total, missing, orphans, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, datetime('now')) "
            "ON CONFLICT(series_url, have_sig) DO UPDATE SET "
            "online_total = excluded.online_total, "
            "missing = excluded.missing, "
            "orphans = excluded.orphans, "
            "fetched_at = excluded.fetched_at",
            (
                series_url,
                have_sig,
                int(online_total),
                json.dumps(missing if isinstance(missing, dict) else list(missing)),
                json.dumps(list(orphans)) if orphans is not None else None,
            ),
        )
        # Drop only superseded signatures that have gone stale, so a series'
        # sibling language folders (each a different signature, all written in
        # the same run) keep their cached coverage instead of evicting one
        # another.
        conn.execute(
            "DELETE FROM completeness_coverage_cache "
            "WHERE series_url = ? AND have_sig <> ? AND "
            "CAST(strftime('%s','now') - strftime('%s', fetched_at) AS INTEGER) > ?",
            (series_url, have_sig, _COVERAGE_RETENTION_SECONDS),
        )


def completeness_clear_cache():
    """Drop every cached match and coverage row (a full forced rescan)."""
    with session() as conn:
        conn.execute("DELETE FROM completeness_match_cache")
        conn.execute("DELETE FROM completeness_coverage_cache")


# --------------------------------------------------------------------------
# Manual folder -> series matches
# --------------------------------------------------------------------------
def get_folder_match(folder_key):
    """{series_url, title} the user set for this folder name, or None."""
    with session() as conn:
        return _row(
            conn,
            "SELECT series_url, title FROM library_folder_matches WHERE folder_key = ?",
            (folder_key,),
        )


def folder_matches_for_series(series_url):
    """Folder names the user tied to this series."""
    with session() as conn:
        rows = conn.execute(
            "SELECT folder_key FROM library_folder_matches WHERE series_url = ?",
            (series_url,),
        ).fetchall()
        return [row["folder_key"] for row in rows]


def all_folder_matches():
    with session() as conn:
        rows = conn.execute(
            "SELECT folder_key, series_url, title FROM library_folder_matches"
        ).fetchall()
        return {row["folder_key"]: dict(row) for row in rows}


def folder_titles():
    """{folder name: [titles]} it was matched to, by hand or by the check."""
    found = {}
    with session() as conn:
        for row in conn.execute(
            "SELECT folder_key, title FROM library_folder_matches WHERE title != '' "
            "UNION SELECT folder_key, matched_title FROM completeness_match_cache "
            "WHERE series_url != '' AND matched_title != ''"
        ):
            # Other sites than aniworld.to have their name in front of the key
            folder = re.sub(r"^\[[a-z]+\] ", "", row["folder_key"])
            found.setdefault(folder, []).append(row["title"])
    return found


def set_folder_match(folder_key, series_url, title=""):
    with session() as conn:
        conn.execute(
            "INSERT INTO library_folder_matches (folder_key, series_url, title) "
            "VALUES (?, ?, ?) ON CONFLICT(folder_key) DO UPDATE SET "
            "series_url = excluded.series_url, title = excluded.title, "
            "created_at = datetime('now')",
            (folder_key, series_url, title or ""),
        )
        # The cached automatic match for this folder no longer applies
        conn.execute(
            "DELETE FROM completeness_match_cache WHERE folder_key = ?", (folder_key,)
        )


def remove_folder_match(folder_key):
    with session() as conn:
        conn.execute(
            "DELETE FROM library_folder_matches WHERE folder_key = ?", (folder_key,)
        )


def completeness_series_with_gaps():
    """Series URLs whose latest cached coverage lists missing episodes."""
    with session() as conn:
        rows = conn.execute(
            "SELECT series_url, missing FROM completeness_coverage_cache c "
            "WHERE fetched_at = (SELECT MAX(fetched_at) FROM "
            "completeness_coverage_cache d WHERE d.series_url = c.series_url)"
        ).fetchall()
        return {
            row["series_url"] for row in rows if row["missing"] not in ("", "[]", "{}")
        }


def backfill_attempted_recently(series_url, folder, days):
    with session() as conn:
        row = conn.execute(
            "SELECT 1 FROM autosync_backfill_attempts WHERE series_url = ? "
            "AND folder = ? AND attempted_at > datetime('now', ?)",
            (series_url, folder, f"-{int(days)} days"),
        ).fetchone()
    return row is not None


def mark_backfill_attempt(series_url, folder, days_ago=0):
    """``days_ago`` dates it back, so the copy gets its next turn earlier."""
    when = f"-{int(days_ago)} days"
    with session() as conn:
        conn.execute(
            "INSERT INTO autosync_backfill_attempts (series_url, folder, attempted_at) "
            "VALUES (?, ?, datetime('now', ?)) "
            "ON CONFLICT(series_url, folder) DO UPDATE SET "
            "attempted_at = excluded.attempted_at",
            (series_url, folder, when),
        )


# ---------------------------------------------------------------------------
# File health (probe results per video file, keyed by path, size and mtime)
# ---------------------------------------------------------------------------
def file_health_cached(path, size, mtime):
    """Stored probe of ``path`` if the file still has this size and mtime."""
    with session() as conn:
        return _row(
            conn,
            "SELECT duration, has_video, has_audio, error FROM file_health_cache "
            "WHERE path = ? AND size = ? AND mtime = ?",
            (str(path), int(size), float(mtime)),
        )


def file_health_store(path, size, mtime, duration, has_video, has_audio, error):
    with session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO file_health_cache "
            "(path, size, mtime, duration, has_video, has_audio, error, checked_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))",
            (
                str(path),
                int(size),
                float(mtime),
                duration,
                int(bool(has_video)),
                int(bool(has_audio)),
                error,
            ),
        )


def file_health_forget(path):
    with session() as conn:
        conn.execute("DELETE FROM file_health_cache WHERE path = ?", (str(path),))


def queue_items_with_errors():
    """Finished queue rows that still list failed episodes."""
    with session() as conn:
        rows = conn.execute(
            "SELECT id, series_url, custom_path_id, status, errors FROM download_queue "
            "WHERE status IN ('completed', 'failed') AND errors NOT IN ('', '[]')"
        ).fetchall()
    return [dict(row) for row in rows]


def settle_queue_item(queue_id):
    """Mark a finished row done: its failed episodes are on disk after all.

    The finish time stays as it was, so nothing that watches it reports again.
    """
    with session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = 'completed', errors = '[]' "
            "WHERE id = ? AND status IN ('completed', 'failed')",
            (queue_id,),
        )
