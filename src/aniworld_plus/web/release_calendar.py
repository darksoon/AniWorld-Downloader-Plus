"""The release calendars of aniworld.to and s.to.

Both sites answer ``/api/calendar`` with every episode of the last days and the
next ones: when it comes, in which language, and whether it is out already.
One request per site replaces looking at every series page.

It feeds three things:
* the calendar page, with the series from your library marked,
* AutoSync, which learns about episodes that already left the "newest" list,
  and about s.to, which has no such list,
* a message once a German dub of a series you hold with subtitles (or have on
  the watch list) gets a date.

``released`` is what counts, not the date: episodes come early and late.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import GLOBAL_SESSION
from ..logger import get_logger
from ..providers import normalize_url
from . import db

logger = get_logger(__name__)

SITES = {
    "aniworld": "https://aniworld.to",
    "sto": "https://serienstream.to",
}
FETCH_SECONDS = 15 * 60  # the sites cache their answer for five minutes
RETRY_SECONDS = 2 * 60  # after a failed request
STALE_SECONDS = 24 * 3600  # an older answer is better than none, up to a day
CHECK_SECONDS = 3600
PAGE_SECONDS = 30  # an older page is shown at once and rebuilt behind it
NEWS_DAYS = 7

DUB = "German Dub"
SUB = "German Sub"
LANGUAGES = (DUB, SUB, "English Dub", "English Sub")

_URL = re.compile(
    # An episode that is not out yet only links to its season, or the series
    r"(/(?:anime|serie)/(?:stream/)?[^/?#\s]+)(?:/staffel-(\d+)(?:/episode-(\d+))?)?/?"
)
_COVER = re.compile(r"/media/images/[\w./-]+")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_calendar_news (
    key TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    season INTEGER,
    episode INTEGER,
    date TEXT,
    time TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)
"""

_cache = {}  # site -> {"at", "entries", "ok_at", "error"}
_fetch_locks = {site: threading.Lock() for site in SITES}
_lock = threading.Lock()
_started = False
_page = {}  # {"at", "library", "items", "failed"}, the page as last built
_page_lock = threading.Lock()  # one build at a time
_looked_for = set()  # (watch list id, episode URL) a check was started for


# ---------------------------------------------------------------------------
# Reading the sites
# ---------------------------------------------------------------------------
def _language(site, raw):
    """The app's language name for one entry, None when it is another one."""
    if site == "sto":
        number = raw.get("language_id")
        return {1: DUB, 2: "English Dub", 3: SUB}.get(
            number if type(number) is int else None
        )
    audio, subtitle = raw.get("audio_lang"), raw.get("subtitle_lang")
    if not all(value is None or isinstance(value, str) for value in (audio, subtitle)):
        return None
    if not subtitle:
        return {"de": DUB, "en": "English Dub"}.get(audio)
    return {"de": SUB, "en": "English Sub"}.get(subtitle)


def _entry(site, raw):
    """One checked entry, None when the site sent something unusable."""
    if not isinstance(raw, dict):
        return None
    url, day, title = raw.get("url"), raw.get("date"), raw.get("title")
    if not all(isinstance(value, str) for value in (url, day, title)):
        return None
    link = _URL.fullmatch(url)
    season, episode = raw.get("season"), raw.get("episode")
    if type(season) is not int or type(episode) is not int:
        return None
    if season < 0 or episode < 1:
        return None
    if not link or not _DATE.fullmatch(day) or not title.strip():
        return None
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    language = _language(site, raw)
    if language is None:
        return None
    base = SITES[site]
    clock = raw.get("time")
    if not isinstance(clock, str) or not _TIME.fullmatch(clock) or clock == "00:00":
        clock = None  # s.to only knows the day
    cover = raw.get("cover_url")
    if not isinstance(cover, str) or not _COVER.fullmatch(cover) or ".." in cover:
        cover = ""
    if link[2] and int(link[2]) != season or link[3] and int(link[3]) != episode:
        return None
    episode_url = normalize_url(f"{base}{link[1]}/staffel-{season}/episode-{episode}")
    return {
        "site": site,
        "date": day,
        "time": clock,
        "title": title.strip()[:300],
        "season": season,
        "episode": episode,
        "language": language,
        "released": raw.get("released") is True,
        "url": episode_url,
        "series_url": episode_url.split("/staffel-")[0],
        "cover": base + cover if cover else "",
    }


def _download(site):
    response = GLOBAL_SESSION.get(SITES[site] + "/api/calendar", timeout=20)
    response.raise_for_status()
    return response.json()


def _parse(site, payload):
    if not isinstance(payload, dict):
        raise TypeError("unexpected calendar format")
    entries = []
    for day in payload.values():
        for raw in day if isinstance(day, list) else ():
            entry = _entry(site, raw)
            if entry:
                entries.append(entry)
    return entries


def fetch(site):
    """(entries, failed) of one site; ``failed`` when the site did not answer."""
    with _fetch_locks[site]:
        now = time.time()
        held = _cache.get(site)
        if held:
            wait = RETRY_SECONDS if held["failed"] else FETCH_SECONDS
            if now - held["at"] < wait:
                return held["entries"], held["failed"]
        try:
            entries = _parse(site, _download(site))
            _cache[site] = {
                "at": now,
                "ok_at": now,
                "entries": entries,
                "failed": False,
            }
        except Exception as exc:
            logger.warning("calendar: %s did not answer: %s", site, exc)
            fresh = held and now - held["ok_at"] < STALE_SECONDS
            _cache[site] = {
                "at": now,
                "ok_at": held["ok_at"] if held else 0,
                "entries": held["entries"] if fresh else [],
                "failed": True,
            }
        return _cache[site]["entries"], _cache[site]["failed"]


def all_entries():
    """(entries of every site, [sites that did not answer])."""
    entries, failed = [], []
    for site in SITES:
        found, broken = fetch(site)
        entries += found
        if broken:
            failed.append(site)
    return entries, failed


# ---------------------------------------------------------------------------
# The library
# ---------------------------------------------------------------------------
def library_copies(series_urls):
    """{series URL: [copy, ...]} for the given series that have a folder.

    Only folders tied to their series, by hand or by the completeness check,
    count. A similar name alone would mark (and load) the wrong series.
    """
    from . import autosync
    from .completeness import _cache_key, sites_for_path

    copies = {}
    if not series_urls:
        return copies
    # Read once: a library has hundreds of folders, most of them films
    manual = db.all_folder_matches()
    matched = db.completeness_match_urls()
    sites = {}
    for folder, path_id, lang_folder, root_name in autosync._library_folders():
        if folder.name in manual:
            series_url = manual[folder.name]["series_url"]
        else:
            if path_id not in sites:
                sites[path_id] = sites_for_path(path_id)
            keys = (_cache_key(folder.name, site) for site in sites[path_id])
            series_url = next((matched[key] for key in keys if key in matched), None)
        if not series_url:
            continue
        series_url = normalize_url(series_url)
        if series_url in series_urls:
            copies.setdefault(series_url, []).append(
                {
                    "folder": folder,
                    "custom_path_id": path_id,
                    "lang_folder": lang_folder,
                    "root_name": root_name,
                }
            )
    return copies


def _copy_state(copy):
    """What one copy holds: its (season, episode) numbers and its languages."""
    from . import autosync
    from .media import episode_files_in_folder

    try:
        have = set(episode_files_in_folder(copy["folder"]))
    except OSError:
        have = set()
    return have, autosync.detect_languages(copy["folder"], copy["lang_folder"])


def _watched():
    from . import watchlist

    return {entry["series_url"]: entry for entry in watchlist.entries()}


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _today():
    """The day in Germany, whose dates both sites print."""
    try:
        now = datetime.now(ZoneInfo("Europe/Berlin"))
    except ZoneInfoNotFoundError:  # no timezone data on this system
        now = datetime.now().astimezone()
    return now.date().isoformat()


def _group(entries):
    """One item per episode and day, its languages side by side."""
    grouped = {}
    for entry in entries:
        key = (entry["url"], entry["date"])
        item = grouped.get(key)
        if item is None:
            item = grouped[key] = {
                name: entry[name]
                for name in (
                    "site",
                    "date",
                    "time",
                    "title",
                    "season",
                    "episode",
                    "url",
                    "series_url",
                    "cover",
                )
            }
            item["tracks"] = []
        item["tracks"].append(
            {
                "language": entry["language"],
                "time": entry["time"],
                "released": entry["released"],
            }
        )
        if entry["time"] and (not item["time"] or entry["time"] < item["time"]):
            item["time"] = entry["time"]
    for item in grouped.values():
        item["tracks"].sort(key=lambda track: LANGUAGES.index(track["language"]))
    return sorted(
        grouped.values(),
        key=lambda item: (item["date"], item["time"] or "99:99", item["title"].lower()),
    )


def _status(item, copies):
    """have, missing (out in a language of yours) or coming, None if not yours."""
    if not copies:
        return None
    number = (item["season"], item["episode"])
    if any(number in have for have, _ in copies):
        return "have"
    wanted = set().union(*(languages for _, languages in copies))
    released = {t["language"] for t in item["tracks"] if t["released"]}
    if released & wanted or (released and not wanted):
        return "missing"
    return "coming"


def _build_page():
    """Read both sites and the library; keeps and returns the result."""
    from .settings_store import library_enabled

    global _page
    library = library_enabled()
    entries, failed = all_entries()
    items = _group(entries)
    copies, states = {}, {}
    if library:
        try:
            copies = library_copies({item["series_url"] for item in items})
            states = {
                url: [_copy_state(copy) for copy in found]
                for url, found in copies.items()
            }
        except Exception:  # the calendar is worth showing without the marks
            logger.warning("calendar: could not read the library", exc_info=True)
            copies, states = {}, {}
    for item in items:
        held = copies.get(item["series_url"])
        item["status"] = _status(item, states.get(item["series_url"]))
        item["mine"] = bool(held)
        if held:
            first = held[0]
            item["folder"] = first["folder"].name
            item["where"] = " / ".join(
                part for part in (first["root_name"], first["lang_folder"]) if part
            )
    _page = {"at": time.time(), "library": library, "items": items, "failed": failed}
    return _page


def _rebuild_page():
    """Build the page behind the visitor's back; the lock is already held."""
    try:
        _build_page()
    except Exception:
        logger.exception("calendar: could not refresh the page")
    finally:
        _page_lock.release()


def _current_page():
    """(page, refreshing): the held page at once, a new one only without it."""
    from .settings_store import library_enabled

    def usable(page):
        return (
            page
            and page["library"] == library_enabled()
            and time.time() - page["at"] < STALE_SECONDS
        )

    page = _page
    if not usable(page):
        with _page_lock:
            page = _page  # another visitor may have built it meanwhile
            return (page if usable(page) else _build_page()), False
    if time.time() - page["at"] < PAGE_SECONDS:
        return page, False
    if _page_lock.acquire(blocking=False):
        try:
            threading.Thread(
                target=_rebuild_page, name="aniworld-calendar-page", daemon=True
            ).start()
        except RuntimeError:  # no thread to be had, the old page will do
            _page_lock.release()
            return page, False
    return page, True


def overview(admin=True):
    """Everything the calendar page shows.

    ``refreshing`` tells the page that a newer answer is on its way.
    """
    page, refreshing = _current_page()
    watched = _watched() if admin else {}
    return {
        "today": _today(),
        # Copies: the held page is shared between visitors
        "items": [
            {**item, "watched": item["series_url"] in watched} for item in page["items"]
        ],
        "failed": page["failed"],
        "refreshing": refreshing,
    }


# ---------------------------------------------------------------------------
# AutoSync
# ---------------------------------------------------------------------------
def missed_releases(known_series=()):
    """Copies in the library that lack an episode which came out lately.

    ``known_series`` are the ones AutoSync looks at anyway. The records look
    like those of the "newest episodes" list, but name only these episodes.
    """
    from .autosync import _writes_into

    known = {normalize_url(url) for url in known_series}
    entries, _ = all_entries()
    # Season 0 holds films and specials, never loaded on their own
    released = [
        e
        for e in entries
        if e["released"] and e["season"] and e["series_url"] not in known
    ]
    copies = library_copies({e["series_url"] for e in released})
    records = []
    for series_url, found in copies.items():
        episodes = [e for e in released if e["series_url"] == series_url]
        for copy in found:
            # Loosely matched: the download would start a second folder
            if not _writes_into(copy["folder"], series_url, episodes[0]["title"]):
                continue
            have, languages = _copy_state(copy)
            wanted = {}
            for entry in episodes:
                if (entry["season"], entry["episode"]) in have:
                    continue
                if languages and entry["language"] not in languages:
                    continue
                wanted.setdefault(entry["url"], set()).add(entry["language"])
            if not wanted:
                continue
            records.append(
                {
                    **copy,
                    "title": episodes[0]["title"],
                    "series_url": series_url,
                    "new_languages": set().union(*wanted.values()),
                    "new_episodes_with_langs": wanted,
                    "announced_only": True,
                }
            )
    return records


# ---------------------------------------------------------------------------
# News about German dubs
# ---------------------------------------------------------------------------
def _remember(entries):
    """Store what is new; returns the entries never reported before."""
    fresh = []
    with _lock, db.session() as conn:
        conn.execute(_SCHEMA)
        for entry in entries:
            key = f"{entry['series_url']}#{entry['season']}"
            done = conn.execute(
                "INSERT OR IGNORE INTO homelab_calendar_news "
                "(key, title, season, episode, date, time) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    key,
                    entry["title"],
                    entry["season"],
                    entry["episode"],
                    entry["date"],
                    entry["time"],
                ),
            )
            if done.rowcount:
                fresh.append(entry)
    return fresh


def news():
    """Dub dates found in the last days, for the bell."""
    with db.session() as conn:
        conn.execute(_SCHEMA)
        rows = conn.execute(
            "SELECT * FROM homelab_calendar_news WHERE created_at >= "
            "datetime('now', ?) ORDER BY created_at DESC",
            (f"-{NEWS_DAYS} days",),
        ).fetchall()
    return [dict(row) for row in rows]


def _when(entry):
    day = date.fromisoformat(entry["date"]).strftime("%d.%m.")
    return f"am {day}" + (f" um {entry['time']} Uhr" if entry["time"] else "")


def check_dubs():
    """Report the first date of a dub that is waited for. Returns the entries."""
    from . import notify_prefs, watchlist

    entries, _ = all_entries()
    dubs = [e for e in entries if e["language"] == DUB and e["season"]]
    watched = _watched()

    # Out already and on the watch list: look now, not in a few hours
    for url, entry in watched.items():
        last = (entry.get("checked_at") or "")[:10]
        fresh = {
            (entry["id"], e["url"])
            for e in dubs
            if e["released"] and e["series_url"] == url and e["date"] >= last
        }
        if fresh - _looked_for:  # once per episode, not every hour of its day
            _looked_for.update(fresh)
            watchlist.start_check(entry["id"])

    first = {}
    for entry in sorted(dubs, key=lambda e: (e["date"], e["episode"])):
        if not entry["released"]:
            first.setdefault((entry["series_url"], entry["season"]), entry)
    copies = library_copies({url for url, _ in first})
    waiting = []
    for (url, _), entry in first.items():
        if url not in watched:
            if not notify_prefs.is_on(url):
                continue
            languages = [_copy_state(copy)[1] for copy in copies.get(url, ())]
            # Every copy known to be subtitled: a dub is news for those only
            if not languages or any(DUB in held or not held for held in languages):
                continue
        waiting.append(entry)
    fresh = _remember(waiting)
    if fresh:
        from . import telegram

        rest = len(fresh) - 15
        lines = [
            f"• {e['title']}, Staffel {e['season']} Folge {e['episode']} {_when(e)}"
            for e in fresh[:15]
        ] + ([f"• und {rest} weitere"] if rest > 0 else [])
        lines_en = [
            f"• {e['title']}, season {e['season']} episode {e['episode']}, "
            f"{e['date']} {e['time'] or ''}".rstrip()
            for e in fresh[:15]
        ] + ([f"• and {rest} more"] if rest > 0 else [])
        link = f"\n{telegram.base_url()}/calendar"
        watchlist._push(
            "dub",
            "📅 Deutsche Synchro angekündigt:\n" + "\n".join(lines) + link,
            "📅 German dub announced:\n" + "\n".join(lines_en) + link,
        )
    return fresh


def _loop():
    time.sleep(10)
    try:
        _current_page()  # so the first visitor after a restart does not wait
    except Exception:
        logger.exception("calendar: could not prepare the page")
    time.sleep(170)  # let the app and the worker settle first
    while True:
        try:
            check_dubs()
        except Exception:
            logger.exception("calendar: check failed")
        time.sleep(CHECK_SECONDS)


def ensure_started():
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="aniworld-calendar", daemon=True).start()
