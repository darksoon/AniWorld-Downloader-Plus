"""Library completeness check (issue #405).

An on-demand, read-only pass over the library: for every title folder it looks
the series up on aniworld.to, compares the episodes available online against the
files already on disk, and reports what is missing.

Unlike AutoSync this is driven by the library itself, not by the newest-episodes
feed, and it never queues or downloads anything. It answers one question -- "do
I have every episode that exists online?" -- for the whole library at once.

The run happens on a background thread; poll ``state()`` for progress and the
final report.
"""

import hashlib
import os
import re
import threading
import time
import unicodedata

from ..logger import get_logger
from ..models.common.numbering import downloaded_episode_owners
from ..providers import normalize_url, resolve_provider
from ..search import query as search_query
from . import db, paths
from .media import episode_files_in_folder, folder_matches_title

logger = get_logger(__name__)

# Default time-to-live for the per-series coverage cache (6 hours). The
# folder->URL match is cached without expiry; only the episode coverage ages,
# so a scheduled re-run still finds newly aired episodes.
_DEFAULT_CACHE_TTL = 6 * 60 * 60


def _cache_ttl():
    """Seconds a cached episode list stays valid; None when 0 (never expires)."""
    try:
        value = int(os.getenv("ANIWORLD_COMPLETENESS_CACHE_TTL", _DEFAULT_CACHE_TTL))
    except (TypeError, ValueError):
        return _DEFAULT_CACHE_TTL
    if value < 0:
        return _DEFAULT_CACHE_TTL
    return value or None


def _have_signature(have):
    """Stable fingerprint of the (season, episode) numbers already on disk."""
    keys = sorted(have.keys()) if hasattr(have, "keys") else sorted(have)
    return hashlib.sha1(repr(keys).encode("utf-8")).hexdigest()


# Trailing decoration the naming template appends: "(2026)", "[imdbid-tt...]".
# Dropped before searching so "Naruto (2002) [imdbid-tt0409591]" searches for
# "Naruto".
_DECORATION = re.compile(r"\s*[([{].*$")
# What other tools put where a title has characters a filesystem dislikes:
# "Dagashi.Kashi", "Online_" for "Online?", "Danmachi; Is It..." for "Danmachi:".
_SEPARATORS = re.compile(r"[._;]+|\s+-\s+")

# Seconds between two requests to the site. A library-wide check otherwise
# fires a search and the season scrapes for every folder back to back, and the
# site starts refusing after a few dozen.
_REQUEST_INTERVAL = 1.5
# Pauses before retrying a search that failed.
_RETRY_DELAYS = (5, 15)
_request_lock = threading.Lock()
_last_request = 0.0

_run_lock = threading.Lock()
_state_lock = threading.Lock()
_state = {"running": False, "report": None, "progress": None}


# ---------------------------------------------------------------------------
# Matching a folder to an online series
# ---------------------------------------------------------------------------
def _search_keyword(folder_name):
    """Turn a folder name into a search term by dropping template decoration."""
    cleaned = _DECORATION.sub("", folder_name).strip()
    return cleaned or folder_name.strip()


def _search_keywords(folder_name):
    """Search terms to try in order: as named, separators as spaces, head only."""
    base = _search_keyword(folder_name)
    spaced = " ".join(_SEPARATORS.sub(" ", base).split())
    head = re.split(r"\s+-\s+|[;:]", base, maxsplit=1)[0]
    head = " ".join(_SEPARATORS.sub(" ", head).split())
    keywords = []
    for keyword in (base, spaced, head):
        if keyword and keyword not in keywords:
            keywords.append(keyword)
    return keywords


def _loose_key(text):
    """Letters and digits only, so "Online_" and "Online?" compare equal."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", text.lower().replace("&", "and"))


def _pace():
    """Wait until the last request to the site is _REQUEST_INTERVAL ago."""
    global _last_request
    with _request_lock:
        wait = _last_request + _REQUEST_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()


def _search(keyword):
    """search_query with pacing, retried after a pause when it fails."""
    error = None
    for delay in (0, *_RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        _pace()
        try:
            return search_query(keyword)
        except Exception as exc:
            error = exc
            logger.info("completeness: search for %r failed: %s", keyword, exc)
    raise error


def _pick(folder_name, results):
    """(title, url) of the result this folder holds, or None.

    The library's own strict match wins. Failing that, a result whose title
    equals the folder name once punctuation is ignored, and then one whose title
    contains it ("Bunny Girl Senpai" in "Rascal Does Not Dream of Bunny Girl
    Senpai"); each only when exactly one result qualifies, so a vague hit never
    pulls a wrong series into the report.
    """
    candidates = []
    for result in results or []:
        title = (result.get("title") or result.get("name") or "").strip()
        url = result.get("url") or ""
        if title and url:
            candidates.append((title, url))
    for title, url in candidates:
        if folder_matches_title(folder_name, title):
            return title, url
    key = _loose_key(_search_keyword(folder_name))
    if len(key) < 4:
        return None
    equal = [c for c in candidates if _loose_key(c[0]) == key]
    if len(equal) == 1:
        return equal[0]
    if len(key) >= 6:
        inside = [c for c in candidates if key in _loose_key(c[0])]
        if len(inside) == 1:
            return inside[0]
    return None


def _match_series_url(folder_name, refresh=False):
    """Best aniworld.to series for a folder.

    Returns ``(series_url, matched_title, None)`` on a hit, or
    ``(None, None, reason)`` when nothing matched or the search failed. Tries
    the folder name as is, then with separators as spaces, then only the part
    before a subtitle, stopping at the first hit.

    A successful match is cached (``refresh`` skips the cache and re-searches),
    so repeat runs do not search aniworld.to again for every folder.
    """
    if not refresh:
        try:
            cached = db.completeness_cached_match(folder_name)
        except Exception:  # pragma: no cover - cache read is best-effort
            cached = None
        if cached:
            return cached["series_url"], cached["matched_title"], None

    failed = False
    for keyword in _search_keywords(folder_name):
        try:
            results = _search(keyword)
        except Exception:
            failed = True
            continue
        hit = _pick(folder_name, results)
        if hit:
            title, url = hit
            series_url = normalize_url(url)
            try:
                db.completeness_store_match(folder_name, series_url, title)
            except Exception:  # pragma: no cover - cache write is best-effort
                logger.debug("completeness: could not cache match for %r", folder_name)
            return series_url, title, None
    return None, None, "search-failed" if failed else "no-match"


# ---------------------------------------------------------------------------
# Comparing online episodes against the files on disk
# ---------------------------------------------------------------------------
def _coverage(series_url, have, refresh=False):
    """(online episode total, list of missing episode URLs) for one series.

    ``have`` is the set of (season, episode) numbers already on disk. The
    mapping from local numbers to online episodes is left to
    ``downloaded_episode_owners`` so absolute vs seasonal numbering lines up the
    same way it does for the "already downloaded" badge and for AutoSync.

    The result is cached per series and per on-disk signature with a TTL, so a
    repeat run within the TTL does not scrape every season again. Downloading an
    episode changes the signature (cache miss, correct); ``refresh`` or an
    expired entry forces a fresh scrape so newly aired episodes are picked up.
    """
    have_sig = _have_signature(have)
    if not refresh:
        try:
            cached = db.completeness_cached_coverage(series_url, have_sig, _cache_ttl())
        except Exception:  # pragma: no cover - cache read is best-effort
            cached = None
        if cached is not None:
            return cached

    _pace()
    series = resolve_provider(series_url).series_cls(url=series_url)
    total = 0
    missing = []
    for season in series.seasons:
        episodes = season.episodes
        downloaded_urls = set(
            downloaded_episode_owners(episodes, have, strict=False).values()
        )
        for episode in episodes:
            total += 1
            if episode.url not in downloaded_urls:
                missing.append(episode.url)
    if total:  # an empty scrape is more likely a hiccup than a series with nothing
        try:
            db.completeness_store_coverage(series_url, have_sig, total, missing)
        except Exception:  # pragma: no cover - cache write is best-effort
            logger.debug("completeness: could not cache coverage for %s", series_url)
    return total, missing


def _title_folders():
    """Every title folder on disk with a human label for where it sits."""
    separated = paths.lang_separation_enabled()
    found = []
    for root_name, _path_id, root in paths.download_roots():
        bases = (
            [(root / name, f"{root_name} / {name}") for name in paths.ALL_LANG_FOLDERS]
            if separated
            else [(root, root_name)]
        )
        for base, label in bases:
            if not base.is_dir():
                continue
            try:
                children = sorted(base.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for folder in children:
                if folder.is_dir() and not folder.name.startswith("."):
                    found.append((folder, label))
    return found


# ---------------------------------------------------------------------------
# Running a check
# ---------------------------------------------------------------------------
def _check_folder(folder, where, refresh=False):
    """One report row for a single title folder, None to leave it out. Never raises."""
    row = {"folder": folder.name, "where": where, "have": 0}
    try:
        have = episode_files_in_folder(folder)
    except Exception as exc:  # pragma: no cover - disk read guard
        return {**row, "status": "error", "reason": str(exc)[:200]}
    row["have"] = len(have)
    if not have:
        return None  # no episode files: not a title folder (or nothing to compare)

    series_url, matched_title, reason = _match_series_url(folder.name, refresh=refresh)
    if not series_url:
        return {**row, "status": reason or "no-match"}

    try:
        total, missing = _coverage(series_url, have, refresh=refresh)
    except Exception as exc:
        return {**row, "status": "error", "reason": str(exc)[:200]}

    return {
        **row,
        "series_url": series_url,
        "matched_title": matched_title,
        "online_total": total,
        "missing": len(missing),
        "missing_episodes": missing,
        "status": "complete" if not missing else "incomplete",
    }


def run_check(limit=None, refresh=False):
    """Walk the library once and return a report dict. Read-only, no queueing.

    Uses the cached matches and coverage unless ``refresh`` is set, which forces
    a fresh search and scrape for every folder.
    """
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError("A completeness check is already running")

    try:
        folders = _title_folders()
        if limit:
            folders = folders[:limit]

        with _state_lock:
            _state["running"] = True
            _state["progress"] = {"done": 0, "total": len(folders)}

        rows = []
        for index, (folder, where) in enumerate(folders, start=1):
            row = _check_folder(folder, where, refresh=refresh)
            if row is not None:
                rows.append(row)
            with _state_lock:
                _state["progress"] = {"done": index, "total": len(folders)}

        report = {
            "checked": len(rows),
            "complete": sum(1 for r in rows if r["status"] == "complete"),
            "incomplete": sum(1 for r in rows if r["status"] == "incomplete"),
            "missing_episodes": sum(r.get("missing", 0) for r in rows),
            "unmatched": sum(
                1 for r in rows if r["status"] in ("no-match", "search-failed")
            ),
            "results": rows,
        }
        with _state_lock:
            _state["report"] = report
            _state["running"] = False
        logger.info(
            "Completeness check: %d checked, %d incomplete, %d missing episode(s)",
            report["checked"],
            report["incomplete"],
            report["missing_episodes"],
        )
        return report
    finally:
        with _state_lock:
            _state["running"] = False
        _run_lock.release()


def mark_started():
    """Flag a run as started before its thread does, so the first status poll
    right after the request does not see the previous report as the result."""
    with _state_lock:
        _state["running"] = True
        _state["progress"] = {"done": 0, "total": 0}


def is_running():
    with _state_lock:
        return _state["running"]


def state():
    """Current running flag, progress and the last finished report."""
    with _state_lock:
        return {
            "running": _state["running"],
            "progress": _state["progress"],
            "report": _state["report"],
        }


def clear_cache():
    """Drop every cached match and coverage row so the next run rescrapes."""
    db.completeness_clear_cache()
