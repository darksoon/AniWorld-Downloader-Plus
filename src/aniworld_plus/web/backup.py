"""Backups of what would be lost with the config folder, and their way back.

A backup is a ZIP with a clean copy of the database (queue, history, watch
list, accounts, matches), the small state files and the settings. One is made
every day and after an update, the newest ones are kept.

Bringing one back swaps the database at the next start: nothing in the running
app would survive its database being replaced underneath it.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import zipfile
import zlib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from ..logger import get_logger

logger = get_logger(__name__)

NAME = re.compile(r"aniworld-\d{8}-\d{6}\.zip")
DATABASE = "aniworld.db"
SETTINGS = "settings.env"
ABOUT = "about.json"
STATE_FILES = (
    "homelab_ignored_episodes.json",
    "homelab_ignored_files.json",
    "homelab_notify_off.json",
    "homelab_queue_pause.json",
    "homelab_upgrades_backfill.json",
)
LOOKS = ("custom.css", "custom.frag")  # plain text, not JSON
# What a damaged ZIP can raise while it is read
UNREADABLE = (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, OSError)
MAX_UPLOAD = 200 * 1024 * 1024
MAX_UNPACKED = 1024 * 1024 * 1024
DAY = 24 * 3600

_lock = threading.Lock()
_started = False


class BackupError(ValueError):
    """The backup cannot be used. ``message`` is written for the page."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _home():
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR)


def folder():
    return _home() / "backups"


def _undo():
    """What a restore has overwritten, until the restart makes it final."""
    return _home() / "restore-undo.json"


def _waiting():
    """The database to start with next time."""
    return _home() / "restore-at-start.db"


def keep():
    """ANIWORLD_BACKUPS: how many automatic backups stay, 0 makes none."""
    try:
        return max(0, min(365, int(os.environ.get("ANIWORLD_BACKUPS", "7"))))
    except ValueError:
        return 7


# ---------------------------------------------------------------------------
# Making one
# ---------------------------------------------------------------------------
def _write(target, settings):
    """Write a backup to a path or file object."""
    from . import db
    from .version import get_version

    copy = _home() / f".backup-{os.getpid()}-{threading.get_ident()}.db"
    db._create_private(copy)
    try:
        with closing(db.get_db()) as source, closing(sqlite3.connect(copy)) as fresh:
            source.backup(fresh)
            fresh.execute("PRAGMA journal_mode=DELETE")
        about = {
            "version": get_version(),
            "made": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as pack:
            pack.writestr(ABOUT, json.dumps(about))
            pack.writestr(SETTINGS, settings)
            pack.write(copy, DATABASE)
            for name in (*STATE_FILES, *LOOKS):
                path = _home() / name
                if path.is_file():
                    pack.write(path, name)
    finally:
        copy.unlink(missing_ok=True)


def make():
    """A backup in the config folder, with the whole .env. Returns its name."""
    from . import db

    folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    env = _home() / ".env"
    settings = env.read_text(encoding="utf-8") if env.is_file() else ""
    with _lock:
        while True:
            name = f"aniworld-{datetime.now():%Y%m%d-%H%M%S}.zip"
            if not (folder() / name).exists():
                break
            time.sleep(0.2)
        part = folder() / f"{name}.part"
        db._create_private(part)  # it holds passwords and tokens
        try:
            _write(part, settings)
            os.replace(part, folder() / name)
        finally:
            part.unlink(missing_ok=True)
    logger.info("Backup made: %s", name)
    return name


def for_download():
    """A backup to take along. Passwords and tokens of the settings stay here."""
    from . import settings_store

    held = io.BytesIO()
    _write(held, settings_store.export_env())
    held.seek(0)
    return held


def _about(path):
    try:
        with zipfile.ZipFile(path) as pack:
            about = json.loads(pack.read(ABOUT))
        return about if isinstance(about, dict) else {}
    except (*UNREADABLE, KeyError, ValueError):
        return {}


def held():
    """The backups in the config folder, newest first."""
    try:
        found = [path for path in folder().iterdir() if NAME.fullmatch(path.name)]
    except OSError:
        return []
    rows = []
    for path in found:
        about = _about(path)
        try:
            size = path.stat().st_size
        except OSError:
            continue
        rows.append(
            {
                "name": path.name,
                "size": size,
                "made": about.get("made"),
                "version": about.get("version"),
            }
        )
    # One dated in the future (the clock was wrong) is not the newest
    rows.sort(key=lambda row: ((_age(row) or 0) >= 0, row["name"]), reverse=True)
    return rows


def _age(row, now=None):
    """Seconds since a backup was made, None when it does not say."""
    try:
        made = datetime.fromisoformat(row["made"]).timestamp()
    except (TypeError, ValueError):
        return None
    # The date in it has no fractions, so a new one may seem a moment old
    return (time.time() if now is None else now) - made


def state():
    return {"backups": held(), "keep": keep(), "waiting": _waiting().exists()}


# ---------------------------------------------------------------------------
# Bringing one back
# ---------------------------------------------------------------------------
def restore_held(name):
    if not NAME.fullmatch(str(name)) or not (folder() / name).is_file():
        raise BackupError("This backup is not there any more")
    with open(folder() / name, "rb") as handle:
        restore(handle)


def restore(handle):
    """Take the settings and state files over and put the database in line."""
    from . import db

    part = _home() / f".restore-{os.getpid()}-{threading.get_ident()}.db"
    try:
        _restore(handle, part, db)
    finally:
        part.unlink(missing_ok=True)


def _restore(handle, part, db):
    try:
        with zipfile.ZipFile(handle) as pack:
            sizes = {info.filename: info.file_size for info in pack.infolist()}
            if DATABASE not in sizes:
                raise BackupError("This is not a backup of AniWorld-Downloader Plus")
            if sum(sizes.values()) > MAX_UNPACKED:
                raise BackupError("The backup is too large")
            values = _settings(pack.read(SETTINGS) if SETTINGS in sizes else b"")
            states = {
                name: json.dumps(json.loads(pack.read(name)))
                for name in STATE_FILES
                if name in sizes
            }
            states |= {
                name: pack.read(name).decode("utf-8") for name in LOOKS if name in sizes
            }
            db._create_private(part)
            with pack.open(DATABASE) as source, open(part, "wb") as target:
                shutil.copyfileobj(source, target)
    except (*UNREADABLE, ValueError) as exc:
        if isinstance(exc, BackupError):
            raise
        logger.warning("Backup could not be read: %s", exc)
        raise BackupError("The backup is damaged") from exc
    _prepare(part)
    cancel_restore()  # another one that was waiting: its settings go first
    make()  # the way back when it was the wrong one
    _remember(states, values)
    try:
        for name, text in states.items():
            _private(_home() / name, text.encode())
        if values:
            from ..env import persist_env_values

            persist_env_values(_home() / ".env", values)
        # Last: from here on the next start uses the backup
        os.replace(part, _waiting())
    except BaseException:
        cancel_restore()
        raise
    logger.info("Backup will be used from the next start on")


def _text(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _remember(states, values):
    """Note what is there now and what comes in its place."""
    from ..env import _env_lines, _read_env_file

    env = _home() / ".env"
    present = {}
    for line in _env_lines(_read_env_file(env)) if env.exists() else []:
        key, equals, value = line.partition("=")
        if equals and key.strip() in values:
            present[key.strip()] = value.strip()
    undo = {
        "files": {name: [_text(_home() / name), new] for name, new in states.items()},
        # A setting that was not there yet goes back to being empty
        "settings": {key: [present.get(key, ""), new] for key, new in values.items()},
    }
    _private(_undo(), json.dumps(undo).encode())


def _private(path, data):
    """Write a file nobody else can read, in one step."""
    from . import db

    part = path.with_name(f"{path.name}.part")
    part.unlink(missing_ok=True)
    db._create_private(part)
    part.write_bytes(data)
    os.replace(part, path)


def _settings(raw):
    """The app's own settings of a backup, ready for the .env."""
    from dotenv import dotenv_values

    from ..env import EnvValueError, check_env_entry, quote_env_value

    found = dotenv_values(stream=io.StringIO(raw.decode("utf-8")), interpolate=False)
    values = {}
    for key, value in found.items():
        if not key.startswith("ANIWORLD_") or value is None:
            continue
        if "${" in value:
            # python-dotenv would fill in another setting on the next start
            logger.warning("Backup: setting %s left out", key)
            continue
        try:
            quoted = quote_env_value(value)
            check_env_entry(key, quoted)
        except EnvValueError:
            logger.warning("Backup: setting %s left out", key)
            continue
        values[key] = quoted
    return values


def _prepare(path):
    """Refuse a database that is not ours, and calm it down."""
    try:
        with closing(sqlite3.connect(path)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("The backup is damaged")
            kinds = {}
            for kind, name in conn.execute("SELECT type, name FROM sqlite_master"):
                kinds.setdefault(kind, set()).add(name)
            if kinds.get("trigger") or kinds.get("view"):
                raise BackupError("This is not a backup of AniWorld-Downloader Plus")
            if not {"users", "download_queue"} <= kinds.get("table", set()):
                raise BackupError("This is not a backup of AniWorld-Downloader Plus")
            # What was waiting back then is not loaded all over again
            conn.execute(
                "UPDATE download_queue SET status = 'cancelled'"
                " WHERE status IN ('queued', 'running')"
            )
            conn.commit()
    except sqlite3.Error as exc:
        logger.warning("Backup: database not usable: %s", exc)
        raise BackupError("The backup is damaged") from exc


def cancel_restore():
    """Stay with the present state: database, state files and settings.

    What was changed by hand since the restore stays as it is now.
    """
    _waiting().unlink(missing_ok=True)
    noted = _text(_undo())
    if noted is None:
        return
    undo = json.loads(noted)
    for name, (old, new) in undo["files"].items():
        path = _home() / name
        if _text(path) != new:
            continue
        if old is None:
            path.unlink(missing_ok=True)
        else:
            _private(path, old.encode())
    from ..env import persist_env_values, read_env_values

    env = _home() / ".env"
    now = read_env_values(env)
    back = {
        key: old
        for key, (old, new) in undo["settings"].items()
        if old != new and now.get(key) == _unquoted(new)
    }
    if back:
        persist_env_values(env, back)
    _undo().unlink(missing_ok=True)


def _unquoted(value):
    from dotenv import dotenv_values

    return dotenv_values(stream=io.StringIO(f"X={value}"), interpolate=False).get("X")


def apply_waiting():
    """Swap the database, called at the start before anything opens it."""
    from . import db

    waiting = _waiting()
    if not waiting.exists():
        return
    present = Path(db.DB_PATH)
    if present.exists():
        _end_swaps(present)
    try:
        _end_access(waiting, present)
    except sqlite3.Error:
        logger.exception("The backup could not be used, the present state stays")
        cancel_restore()
        return
    # Its unwritten changes belong to the old one and would damage the new one
    for ending in ("-wal", "-shm", "-journal"):
        Path(f"{present}{ending}").unlink(missing_ok=True)
    os.replace(waiting, present)
    _undo().unlink(missing_ok=True)
    logger.info("The database of the backup is in use now")


def _end_swaps(present):
    """Put films back that a swap has moved aside: only this database knows."""
    try:
        with closing(sqlite3.connect(present)) as conn:
            rows = conn.execute(
                "SELECT backup, path FROM homelab_upgrades"
                " WHERE status = 'queued' AND backup IS NOT NULL"
            ).fetchall()
    except sqlite3.Error:  # damaged, or from before there were swaps
        return
    for aside, path in rows:
        try:
            os.replace(aside, path)
        except OSError as exc:
            logger.warning("Backup: could not put %s back: %s", aside, exc)


def _end_access(waiting, present):
    """Old sign-ins end, and an API key deleted since then stays deleted."""
    with closing(sqlite3.connect(waiting)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        if "password_changed_at" in columns:
            conn.execute("UPDATE users SET password_changed_at = ?", (time.time(),))
        valid = _present_keys(present)
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        if valid is not None and ("api_keys",) in tables.fetchall():
            held_keys = conn.execute("SELECT id, key_hash FROM api_keys").fetchall()
            conn.executemany(
                "DELETE FROM api_keys WHERE id = ?",
                [(key,) for key, digest in held_keys if digest not in valid],
            )
        conn.commit()


def _present_keys(present):
    """The API keys valid now, None when there never were any (a new machine)."""
    if not present.exists():
        return None
    try:
        with closing(sqlite3.connect(present)) as conn:
            ever = conn.execute(
                "SELECT seq FROM sqlite_sequence WHERE name = 'api_keys'"
            ).fetchone()
            if not ever:
                return None
            return {row[0] for row in conn.execute("SELECT key_hash FROM api_keys")}
    except sqlite3.Error:  # a damaged database is a reason to restore
        return None


# ---------------------------------------------------------------------------
# Every day
# ---------------------------------------------------------------------------
def _due(now=None):
    from .version import get_version

    newest = next(iter(held()), None)
    if newest is None or newest["version"] != get_version():
        return True
    age = _age(newest, now)
    return age is None or not 0 <= age < DAY


def daily():
    """Make a backup when it is time, and drop the oldest ones."""
    if not keep():
        return False
    if not _due():
        return False
    make()
    for old in held()[keep() :]:
        (folder() / old["name"]).unlink(missing_ok=True)
    return True


def _loop():
    time.sleep(90)
    while True:
        try:
            daily()
        except Exception:
            logger.exception("The daily backup failed")
        time.sleep(3600)


def ensure_started():
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="aniworld-backup", daemon=True).start()
