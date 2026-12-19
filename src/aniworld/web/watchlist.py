"""Homelab: watch list, series waiting for a language (usually the German dub).

AutoSync only looks after series that already have a folder in the library.
A title you only know online (subtitled so far, dub announced) would never be
picked up. The watch list keeps such series: every few hours it loads their
season listings, and once episodes are out in the wanted language they are
queued, a Telegram push and a bell entry say so. Later episodes are queued the
same way, so the entry keeps working until you remove it.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime

from ..logger import get_logger
from ..providers import normalize_url, resolve_provider
from . import db

logger = get_logger(__name__)

CHECK_HOURS = float(os.getenv("ANIWORLD_WATCHLIST_HOURS", "4") or 4)
# Only the episode sites carry per-episode language badges
SUPPORTED_HOSTS = ("aniworld.to/", "s.to/", "serienstream.to/")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_watchlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    series_url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    poster_url TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'German Dub',
    custom_path_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    checked_at TEXT,
    found_at TEXT,
    found_count INTEGER NOT NULL DEFAULT 0,
    queued_urls TEXT NOT NULL DEFAULT '[]',
    last_queue_id INTEGER,
    last_error TEXT
)
"""

_lock = threading.Lock()
_run_lock = threading.Lock()
_started = False
_running = False
_last_run = None


def _now():
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _ensure(conn):
    conn.execute(_SCHEMA)


def supported(url):
    return isinstance(url, str) and any(host in url for host in SUPPORTED_HOSTS)


def _row(row):
    item = dict(row)
    try:
        item["queued_count"] = len(json.loads(item.pop("queued_urls") or "[]"))
    except ValueError:
        item["queued_count"] = 0
    return item


def entries():
    with db.session() as conn:
        _ensure(conn)
        rows = conn.execute(
            "SELECT * FROM homelab_watchlist ORDER BY title COLLATE NOCASE"
        ).fetchall()
    return [_row(r) for r in rows]


def get(series_url):
    url = normalize_url(series_url)
    for entry in entries():
        if entry["series_url"] == url:
            return entry
    return None


def add(series_url, title="", poster_url="", language=None, custom_path_id=None):
    from .settings_store import default_language

    url = normalize_url(series_url)
    language = language or default_language()
    with _lock, db.session() as conn:
        _ensure(conn)
        conn.execute(
            "INSERT INTO homelab_watchlist "
            "(series_url, title, poster_url, language, custom_path_id) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(series_url) DO UPDATE SET title=excluded.title, "
            "poster_url=excluded.poster_url, language=excluded.language, "
            "custom_path_id=excluded.custom_path_id",
            (
                url,
                (title or "")[:300],
                (poster_url or "")[:1000],
                language,
                custom_path_id,
            ),
        )
    return get(url)


def remove(series_url=None, entry_id=None):
    with _lock, db.session() as conn:
        _ensure(conn)
        if entry_id is not None:
            conn.execute("DELETE FROM homelab_watchlist WHERE id = ?", (entry_id,))
        elif series_url:
            conn.execute(
                "DELETE FROM homelab_watchlist WHERE series_url = ?",
                (normalize_url(series_url),),
            )


def _update(entry_id, **values):
    if not values:
        return
    cols = ", ".join(f"{key} = ?" for key in values)
    with _lock, db.session() as conn:
        _ensure(conn)
        conn.execute(
            f"UPDATE homelab_watchlist SET {cols} WHERE id = ?",
            (*values.values(), entry_id),
        )


def _downloaded_urls(series_url):
    """Episode URLs of this series that finished fine at some point."""
    with db.session() as conn:
        try:
            rows = conn.execute(
                "SELECT episode_url, series_url FROM homelab_download_history "
                "WHERE status = 'ok'"
            ).fetchall()
        except Exception:  # history table not there yet
            return set()
    target = normalize_url(series_url)
    done = set()
    for episode_url, row_series in rows:
        try:
            if normalize_url(row_series or "") == target:
                done.add(normalize_url(episode_url))
        except Exception:  # a broken row must not stop the check
            logger.debug("watchlist: skipped history row %r", episode_url)
    return done


def available_episodes(series_url, language):
    """(title, poster, [episode URLs out in ``language``]), films and season 0 left out."""
    from .completeness import _episode_languages

    series = resolve_provider(series_url).series_cls(url=series_url)
    found = []
    for season in series.seasons:
        if (
            getattr(season, "are_movies", False)
            or getattr(season, "season_number", None) == 0
        ):
            continue
        episodes = season.episodes
        languages = _episode_languages(season, episodes)
        for episode in episodes:
            if language in (languages.get(episode.url) or ()):
                found.append(episode.url)
    poster = getattr(series, "poster_url", "") or ""
    return getattr(series, "title", "") or "", poster, found


def _push(text):
    try:
        from .captcha_push import _send

        _send(text)
    except Exception:  # a push must never break the check
        logger.warning("watchlist: push failed", exc_info=True)


def _language_text(language):
    return {
        "German Dub": "auf Deutsch",
        "German Sub": "mit deutschen Untertiteln",
        "English Sub": "mit englischen Untertiteln",
        "English Dub": "auf Englisch",
    }.get(language, language)


def check_entry(entry, dry=False):
    """Check one entry; queues new episodes. Returns a short result dict."""
    from .autosync import _default_provider
    from .completeness import _pace

    url = entry["series_url"]
    language = entry["language"]
    _pace()
    title, poster, found = available_episodes(url, language)
    title = title or entry.get("title") or url
    with db.session() as conn:
        _ensure(conn)
        raw = conn.execute(
            "SELECT queued_urls FROM homelab_watchlist WHERE id = ?", (entry["id"],)
        ).fetchone()
    try:
        queued = set(json.loads((raw[0] if raw else None) or "[]"))
    except ValueError:
        queued = set()
    skip = queued | _downloaded_urls(url)
    skip |= db.active_episode_urls(url, language, entry.get("custom_path_id"))
    from . import ignored_episodes

    fresh = [u for u in found if normalize_url(u) not in skip]
    fresh = ignored_episodes.split(fresh)[0]
    result = {"title": title, "available": len(found), "new": len(fresh)}
    updates = {"checked_at": _now(), "last_error": None, "title": title}
    if poster and not entry.get("poster_url"):
        updates["poster_url"] = poster
    if fresh and not dry:
        queue_id = db.add_to_queue(
            title=title,
            series_url=url,
            episodes=fresh,
            language=language,
            provider=_default_provider(),
            custom_path_id=entry.get("custom_path_id"),
            source="watchlist",
        )
        queued |= {normalize_url(u) for u in fresh}
        first = not entry.get("found_at")
        updates.update(
            found_at=_now(),
            found_count=len(found),
            queued_urls=json.dumps(sorted(queued)),
            last_queue_id=queue_id,
        )
        result["queue_id"] = queue_id
        base = os.getenv("ANIWORLD_PUBLIC_URL", "http://aniworld.lan").rstrip("/")
        n = len(fresh)
        folgen = "1 Folge" if n == 1 else f"{n} Folgen"
        head = (
            f"🎉 {title} gibt es jetzt {_language_text(language)}!"
            if first
            else f"⭐ {title}: neu {_language_text(language)}"
        )
        _push(f"{head}\n{folgen} werden geladen.\n{base}/queue")
        logger.info("watchlist: %s, queued %d episode(s)", title, n)
    elif not dry:
        updates["found_count"] = len(found)
    if not dry:
        _update(entry["id"], **updates)
    return result


def run_check(only_id=None):
    """Check every entry (or one). Returns a list of results."""
    global _running, _last_run
    if not _run_lock.acquire(blocking=False):
        return None
    _running = True
    results = []
    try:
        for entry in entries():
            if only_id is not None and entry["id"] != only_id:
                continue
            try:
                results.append({"id": entry["id"], **check_entry(entry)})
            except Exception as exc:
                logger.warning(
                    "watchlist: check of %s failed: %s", entry["series_url"], exc
                )
                _update(entry["id"], checked_at=_now(), last_error=str(exc)[:300])
                results.append({"id": entry["id"], "error": str(exc)[:300]})
        _last_run = _now()
        return results
    finally:
        _running = False
        _run_lock.release()


def is_running():
    return _running


def last_run():
    return _last_run


def start_check(only_id=None):
    if _running:
        return False
    threading.Thread(
        target=run_check, args=(only_id,), name="aniworld-watchlist-now", daemon=True
    ).start()
    return True


def _loop():
    time.sleep(120)  # let the app and the worker settle first
    while True:
        try:
            if entries():
                run_check()
        except Exception:
            logger.exception("watchlist: run failed")
        time.sleep(max(0.25, CHECK_HOURS) * 3600)


def ensure_started():
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="aniworld-watchlist", daemon=True).start()
