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
    "homelab_queue_pause.json",
    "homelab_upgrades_backfill.json",
)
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
            for name in STATE_FILES:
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
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}


def held():
    """The backups in the config folder, newest first."""
    try:
        found = [path for path in folder().iterdir() if NAME.fullmatch(path.name)]
    except OSError:
        return []
    rows = []
    for path in sorted(found, key=lambda p: p.name, reverse=True):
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
    return rows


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
                name: json.loads(pack.read(name))
                for name in STATE_FILES
                if name in sizes
            }
            db._create_private(part)
            with pack.open(DATABASE) as source, open(part, "wb") as target:
                shutil.copyfileobj(source, target)
    except (zipfile.BadZipFile, RuntimeError, OSError, ValueError) as exc:
        if isinstance(exc, BackupError):
            raise
        logger.warning("Backup could not be read: %s", exc)
        raise BackupError("The backup is damaged") from exc
    _prepare(part)
    make()  # the way back when it was the wrong one
    os.replace(part, _waiting())
    for name, data in states.items():
        _private(_home() / name, json.dumps(data).encode())
    if values:
        from ..env import persist_env_values

        persist_env_values(_home() / ".env", values)
    logger.info("Backup will be used from the next start on")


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
            # Everybody signs in again, a password may be another one now
            columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
            if "password_changed_at" in columns:
                conn.execute("UPDATE users SET password_changed_at = ?", (time.time(),))
            conn.commit()
    except sqlite3.Error as exc:
        logger.warning("Backup: database not usable: %s", exc)
        raise BackupError("The backup is damaged") from exc


def cancel_restore():
    """Keep the present database after all. The settings stay as restored."""
    _waiting().unlink(missing_ok=True)


def apply_waiting():
    """Swap the database, called at the start before anything opens it."""
    from . import db

    waiting = _waiting()
    if not waiting.exists():
        return
    # Its unwritten changes belong to the old one and would damage the new one
    for ending in ("-wal", "-shm", "-journal"):
        Path(f"{db.DB_PATH}{ending}").unlink(missing_ok=True)
    os.replace(waiting, db.DB_PATH)
    logger.info("The database of the backup is in use now")


# ---------------------------------------------------------------------------
# Every day
# ---------------------------------------------------------------------------
def _due(now=None):
    from .version import get_version

    newest = next(iter(held()), None)
    if newest is None or newest["version"] != get_version():
        return True
    try:
        made = datetime.fromisoformat(newest["made"]).timestamp()
    except (TypeError, ValueError):
        return True
    return (time.time() if now is None else now) - made >= DAY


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
