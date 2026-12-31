"""Watch list, series waiting for a language (usually the German dub).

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
import sqlite3
import threading
import time
from datetime import UTC, datetime

from ..logger import get_logger
from ..providers import normalize_url, resolve_provider
from . import db

logger = get_logger(__name__)

try:
    CHECK_HOURS = float(os.getenv("ANIWORLD_WATCHLIST_HOURS", "4") or 4)
except ValueError:
    CHECK_HOURS = 4.0
# The page, the push and the bell all promise German, so it is fixed
WATCH_LANGUAGE = "German Dub"
MEANWHILE_LANGUAGE = "German Sub"  # until then, for entries that want it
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
_rerun = None  # an entry starred while a run was busy, checked right after


def _now():
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _ensure(conn):
    conn.execute(_SCHEMA)
    known = {row[1] for row in conn.execute("PRAGMA table_info(homelab_watchlist)")}
    if "meanwhile" not in known:
        try:
            conn.execute(
                "ALTER TABLE homelab_watchlist"
                " ADD COLUMN meanwhile INTEGER NOT NULL DEFAULT 0"
            )
        except sqlite3.OperationalError as exc:  # another thread was faster
            if "duplicate column" not in str(exc):
                raise


def supported(url):
    """Only series pages of the episode sites (not a URL that merely mentions one)."""
    from urllib.parse import urlparse

    if not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if parsed.scheme not in ("http", "https"):
            return False
        if host not in {h.rstrip("/") for h in SUPPORTED_HOSTS}:
            return False
        resolve_provider(url)
    except Exception:
        return False
    return True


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
    url = normalize_url(series_url)
    language = language or WATCH_LANGUAGE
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


def set_meanwhile(entry_id, enabled):
    """Whether episodes not dubbed yet are loaded with subtitles for now."""
    with _lock, db.session() as conn:
        _ensure(conn)
        return bool(
            conn.execute(
                "UPDATE homelab_watchlist SET meanwhile = ? WHERE id = ?",
                (int(enabled), entry_id),
            ).rowcount
        )


def _queue_meanwhile(entry, title, dubbed, by_hand=False):
    """Queue what is only out with subtitles. The dub joins the file later."""
    from . import history, ignored_episodes
    from .autosync import _default_provider

    url, path_id = entry["series_url"], entry.get("custom_path_id")
    _title, _poster, found = available_episodes(url, MEANWHILE_LANGUAGE)
    skip = {normalize_url(u) for u in dubbed}
    for language in (entry["language"], MEANWHILE_LANGUAGE):
        skip |= _downloaded_urls(url, language)
        skip |= db.active_episode_urls(url, language, path_id)
    fresh = ignored_episodes.split([u for u in found if normalize_url(u) not in skip])[
        0
    ]
    if not by_hand:
        paused = history.failure_pauses(fresh)
        fresh = [u for u in fresh if u not in paused]
    if not fresh:
        return 0
    db.add_to_queue(
        title=title,
        series_url=url,
        episodes=fresh,
        language=MEANWHILE_LANGUAGE,
        provider=_default_provider(),
        custom_path_id=path_id,
        source="watchlist",
    )
    logger.info("watchlist: %s, %d episode(s) with subtitles", title, len(fresh))
    return len(fresh)


def _downloaded_urls(series_url, language):
    """Episode URLs of this series that finished fine in ``language``.

    A copy with subtitles does not count: the entry waits for the dub.
    """
    target = normalize_url(series_url)
    slug = target.rstrip("/").rsplit("/", 1)[-1]
    with db.session() as conn:
        try:
            rows = conn.execute(
                "SELECT episode_url, series_url FROM homelab_download_history "
                "WHERE status IN ('ok', 'present') AND language = ? AND series_url LIKE ?",
                (language, f"%{slug}%"),
            ).fetchall()
        except Exception:  # history table not there yet
            return set()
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


def _push(event, german, english):
    try:
        from . import telegram

        telegram.push(event, german, english)
    except Exception:  # a push must never break the check
        logger.warning("watchlist: push failed", exc_info=True)


def _language_text(language):
    return {
        "German Dub": "auf Deutsch",
        "German Sub": "mit deutschen Untertiteln",
        "English Sub": "mit englischen Untertiteln",
        "English Dub": "auf Englisch",
    }.get(language, language)


def check_entry(entry, dry=False, by_hand=False):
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
    if raw is None:  # removed from the list while this run was busy
        return {"title": title, "available": len(found), "new": 0, "removed": True}
    try:
        queued = set(json.loads(raw[0] or "[]"))
    except ValueError:
        queued = set()
    # Only what is on disk or still waiting counts: an episode whose download
    # failed (dead hoster, cancelled) is queued again on a later check.
    skip = _downloaded_urls(url, language)
    skip |= db.active_episode_urls(url, language, entry.get("custom_path_id"))
    from . import ignored_episodes

    fresh = [u for u in found if normalize_url(u) not in skip]
    fresh = ignored_episodes.split(fresh)[0]
    if not by_hand:
        # An episode that keeps failing waits a few hours, like in Auto-Sync
        from . import history

        paused = history.failure_pauses(fresh)
        fresh = [u for u in fresh if u not in paused]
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
        news = [u for u in fresh if normalize_url(u) not in queued]
        queued |= {normalize_url(u) for u in fresh}
        first = not entry.get("found_at")
        updates.update(
            found_at=_now(),
            found_count=len(found),
            queued_urls=json.dumps(sorted(queued)),
            last_queue_id=queue_id,
        )
        result["queue_id"] = queue_id
        _update(entry["id"], **updates)  # remember before the push can fail
        updates = {}
        from . import telegram

        base = telegram.base_url()
        n = len(news)
        folgen = "1 Folge" if n == 1 else f"{n} Folgen"
        head = (
            f"🎉 {title} gibt es jetzt {_language_text(language)}!"
            if first
            else f"⭐ {title}: neu {_language_text(language)}"
        )
        if news:  # a retry of a failed episode is no news
            head_en = (
                f"🎉 {title} is now out: {language}!"
                if first
                else f"⭐ {title}: new in {language}"
            )
            episodes_en = "1 episode is" if n == 1 else f"{n} episodes are"
            _push(
                "dub",
                f"{head}\n{folgen} werden geladen.\n{base}/queue",
                f"{head_en}\n{episodes_en} being downloaded.\n{base}/queue",
            )
        logger.info("watchlist: %s, queued %d episode(s)", title, len(fresh))
    elif not dry:
        updates["found_count"] = len(found)
    if not dry and updates:
        _update(entry["id"], **updates)
    if entry.get("meanwhile") and not dry:
        result["meanwhile"] = _queue_meanwhile(entry, title, found, by_hand)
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
                results.append(
                    {
                        "id": entry["id"],
                        **check_entry(entry, by_hand=only_id is not None),
                    }
                )
            except Exception as exc:
                logger.warning(
                    "watchlist: check of %s failed: %s", entry["series_url"], exc
                )
                _update(entry["id"], checked_at=_now(), last_error=str(exc)[:300])
                results.append({"id": entry["id"], "error": str(exc)[:300]})
        if only_id is None:  # "last check" means the whole list
            _last_run = _now()
        return results
    finally:
        _running = False
        _run_lock.release()
        _after_run()


def _after_run():
    """Check what was starred while the last run was busy."""
    global _rerun
    with _lock:
        pending, _rerun = _rerun, None
    if pending is not None:
        start_check(None if pending == "all" else pending)


def is_running():
    return _running


def last_run():
    return _last_run


def start_check(only_id=None):
    global _rerun
    with _lock:
        busy = _running or _run_lock.locked()
        if busy:
            _rerun = only_id if _rerun in (None, only_id) else "all"
    if busy:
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
