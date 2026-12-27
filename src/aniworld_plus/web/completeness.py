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

import contextlib
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

from ..config import ARCHIVE_PATTERN, MEDIATHEK_PATTERN
from ..logger import get_logger
from ..models.common.numbering import downloaded_episode_owners
from ..providers import normalize_url, resolve_provider
from ..search import query as search_query
from . import catalog, db, filehealth, notify_prefs, paths
from .media import (
    EPISODE_RE,
    episode_files_in_folder,
    episode_keys,
    folder_matches_title,
)

logger = get_logger(__name__)

# Default time-to-live for the per-series coverage cache (24 hours). The
# folder->URL match is cached without expiry; only the episode coverage ages,
# so a scheduled re-run still finds newly aired episodes.
_DEFAULT_CACHE_TTL = 24 * 60 * 60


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
    return hashlib.sha1(repr(keys).encode("utf-8"), usedforsecurity=False).hexdigest()


# Trailing decoration the naming template appends: "(2026)", "[imdbid-tt...]".
# Dropped before searching so "Naruto (2002) [imdbid-tt0409591]" searches for
# "Naruto".
_DECORATION = re.compile(r"\s*[([{].*$")
# Only the "[imdbid-...]" style tags: "Fruits Basket (2019)" keeps its year,
# which is how the remake tells itself apart from the 2001 series
_TAGS = re.compile(r"\s*[\[{].*$")
# What other tools put where a title has characters a filesystem dislikes:
# "Dagashi.Kashi", "Online_" for "Online?", "Danmachi; Is It..." for "Danmachi:".
_SEPARATORS = re.compile(r"[._;]+|\s+-\s+")

# Seconds between two requests to the site. A library-wide check otherwise
# fires a search and the season scrapes for every folder back to back, and the
# site starts refusing after a few dozen.
_REQUEST_INTERVAL = 1.5
# The search is limited on its own: 30 a minute on aniworld.to.
_SEARCH_INTERVAL = 2.2
# After this many searches in a row failed (each with its retries), the site is
# left alone for a while instead of asking for every remaining folder.
_SEARCH_FAILURES = 3
_SEARCH_BREAK = 10 * 60
# Pauses before retrying a search that failed.
_RETRY_DELAYS = (5, 15)
_request_lock = threading.Lock()
_last_request = 0.0
_last_search = {}  # site -> when it was searched last
_search_failures = {}  # site -> (failed in a row, when the last one failed)

_run_lock = threading.Lock()
_state_lock = threading.Lock()
_state = {"running": False, "report": None, "progress": None}
# Stop a running check, what was checked so far is kept
_cancel = threading.Event()
# How long a started run waits for the check of a single title to finish
_START_WAIT = 120
_LOOP_START = 15 * 60
_LOOP_PAUSE = 30 * 60
_loop_started = False
# A folder no search found is searched again after this long, not on every run
_MISS_TTL = 24 * 60 * 60
# The last report survives a restart of the web UI
_REPORT_FILE = "completeness-report.json"


def _report_path():
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / _REPORT_FILE


_save_lock = threading.Lock()


def _save_report(report):
    """Write the report, unless a newer one has replaced it in the meantime."""
    with _save_lock:
        with _state_lock:
            if _state.get("report") is not report:
                return
            payload = json.dumps(report)
        try:
            path = _report_path()
            fd, tmp = tempfile.mkstemp(
                dir=path.parent, prefix=".report.", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                os.replace(tmp, path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
        except Exception as exc:  # pragma: no cover - best-effort write
            logger.debug("completeness: could not save the report: %s", exc)


def _load_report():
    try:
        report = json.loads(_report_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(report, dict):
        return None
    results = report.get("results")
    if not isinstance(results, list) or not all(isinstance(r, dict) for r in results):
        return None
    return report


# ---------------------------------------------------------------------------
# Matching a folder to an online series
# ---------------------------------------------------------------------------
def _search_keyword(folder_name):
    """Turn a folder name into a search term by dropping template decoration."""
    cleaned = _DECORATION.sub("", folder_name).strip()
    return cleaned or folder_name.strip()


def _name_with_year(folder_name):
    """The folder name without tags but with a "(2019)" it may carry."""
    cleaned = _TAGS.sub("", folder_name).strip()
    return cleaned or folder_name.strip()


def _catalog_hit(folder_name):
    """(title, url) from the aniworld.to catalogue, the year-specific entry first.

    "Fruits Basket (2019) [imdbid-...]" is the remake, listed as "Fruits Basket
    (2019)"; looking up "Fruits Basket" alone would pick the 2001 series.
    """
    full = _name_with_year(folder_name)
    base = _search_keyword(folder_name)
    if full != base:
        hit = catalog.exact_match([full])
        if hit:
            return hit
    return catalog.exact_match([base])


def _search_keywords(folder_name):
    """Search terms to try in order: as named, separators as spaces, head only."""
    base = _search_keyword(folder_name)
    spaced = " ".join(_SEPARATORS.sub(" ", base).split())
    head = re.split(r"\s+-\s+|[;:]", base, maxsplit=1)[0]
    head = " ".join(_SEPARATORS.sub(" ", head).split())
    keywords = []
    for keyword in (base, spaced, head):
        # A head like "ES" or "IT" matches half the catalogue: never search it
        if keyword is head and keyword != base and len(_loose_key(keyword)) < 4:
            continue
        if keyword and keyword not in keywords:
            keywords.append(keyword)
    return keywords


def _loose_key(text):
    """Letters and digits only, so "Online_" and "Online?" compare equal."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", text.lower().replace("&", "and"))


def _pace(search_site=None):
    """Wait until the last request to the site is _REQUEST_INTERVAL ago.

    ``search_site`` marks a search there, which keeps its own, longer distance.
    """
    global _last_request
    with _request_lock:
        ready = _last_request + _REQUEST_INTERVAL
        if search_site in _last_search:
            ready = max(ready, _last_search[search_site] + _SEARCH_INTERVAL)
        wait = ready - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
        if search_site:
            _last_search[search_site] = _last_request


_SITE_SEARCH_LIMIT = 40


def _site_search(site, keyword):
    """One page or two of a site's search, never every result page."""
    from . import sitesearch

    query = sitesearch.SITE_SEARCH.get(site)
    if query is None:
        return []
    try:
        raw = query(keyword, limit=_SITE_SEARCH_LIMIT)
    except TypeError:  # a search without a limit
        raw = query(keyword)
    return sitesearch._normalise(site, raw or [], keyword)


def _cache_key(folder_name, site):
    """Match/miss cache key: aniworld keeps the bare name, other sites a prefix."""
    return folder_name if site == "aniworld" else f"[{site}] {folder_name}"


def _search(keyword, site="aniworld"):
    """Search one site with pacing, retried after a pause when it fails."""
    failures, failed_at = _search_failures.get(site, (0, 0.0))
    if failures >= _SEARCH_FAILURES:
        if time.monotonic() - failed_at < _SEARCH_BREAK:
            raise RuntimeError(f"The search on {site} keeps failing, taking a break")
        failures = 0
    error = None
    for delay in (0, *_RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        _pace(site)
        try:
            if site == "aniworld":
                results = search_query(keyword)
            else:
                results = _site_search(site, keyword)
        except Exception as exc:
            error = exc
            logger.info("completeness: search for %r failed: %s", keyword, exc)
        else:
            _search_failures.pop(site, None)
            return results
    _search_failures[site] = (failures + 1, time.monotonic())
    if failures + 1 == _SEARCH_FAILURES:
        logger.warning("completeness: search on %s keeps failing, pausing it", site)
    raise error


def _pick(folder_name, results):
    """(title, url) of the result this folder holds, or None.

    The library's own strict match wins. Failing that, a result whose title
    equals the folder name once punctuation is ignored, and then one whose title
    contains it ("Bunny Girl Senpai" in "Rascal Does Not Dream of Bunny Girl
    Senpai"); each only when exactly one result qualifies, so a vague hit never
    pulls a wrong series into the report. A single word has to start the title:
    "Avatar" is not "The King's Avatar".
    """
    candidates = []
    for result in results or []:
        title = (result.get("title") or result.get("name") or "").strip()
        url = result.get("url") or ""
        if title and url:
            candidates.append((title, url))
    key = _loose_key(_search_keyword(folder_name))
    # "The Office (US)" and "Fruits Basket (2019)": the bracket is part of the
    # title there, so a result carrying it wins over the bare name
    full_key = _loose_key(_name_with_year(folder_name))
    if full_key != key and len(full_key) >= 4:
        full = [c for c in candidates if _loose_key(c[0]) == full_key]
        if len(full) == 1:
            return full[0]
    strict = [c for c in candidates if folder_matches_title(folder_name, c[0])]
    if len(strict) > 1:
        # When none is exact the pick is too vague to trust
        exact = [c for c in strict if _loose_key(c[0]) == key]
        return exact[0] if len(exact) == 1 else None
    if strict:
        return strict[0]
    if len(key) < 4:
        return None
    equal = [c for c in candidates if _loose_key(c[0]) == key]
    if len(equal) == 1:
        return equal[0]
    if len(key) >= 6:
        words = _SEPARATORS.sub(" ", _search_keyword(folder_name)).split()
        inside = [
            c
            for c in candidates
            if key in _loose_key(c[0])
            and (len(words) > 1 or _loose_key(c[0]).startswith(key))
        ]
        if len(inside) == 1:
            return inside[0]
    return None


def _match_series_url(folder_name, refresh=False, site="aniworld"):
    """Best series on ``site`` (aniworld.to or s.to) for a folder.

    Returns ``(series_url, matched_title, None)`` on a hit, or
    ``(None, None, reason)`` when nothing matched or the search failed. Tries
    the folder name as is, then with separators as spaces, then only the part
    before a subtitle, stopping at the first hit.

    A successful match is cached (``refresh`` skips the cache and re-searches),
    so repeat runs do not search aniworld.to again for every folder.
    """
    try:
        manual = db.get_folder_match(folder_name)
    except Exception:  # pragma: no cover - best-effort read
        manual = None
    if manual:  # set by hand, so it wins even over a refreshing run
        return manual["series_url"], manual["title"], None

    key = _cache_key(folder_name, site)

    if not refresh:
        try:
            cached = db.completeness_cached_match(key)
        except Exception:  # pragma: no cover - cache read is best-effort
            cached = None
    else:
        cached = None

    # The local catalogue knows every aniworld.to series by all its names
    hit = None
    if site == "aniworld":
        try:
            hit = _catalog_hit(folder_name)
        except Exception:  # pragma: no cover - the catalogue is only a shortcut
            hit = None
    if cached:
        # A match cached by an older, looser rule is corrected once the
        # catalogue names one series unambiguously; otherwise it stands
        if not hit or normalize_url(hit[1]) == normalize_url(cached["series_url"]):
            return cached["series_url"], cached["matched_title"], None
        logger.info(
            "completeness: %r was matched to %s, the catalogue says %s",
            folder_name,
            cached["series_url"],
            hit[1],
        )
    if hit:
        title, url = hit
        series_url = normalize_url(url)
        try:
            db.completeness_store_match(key, series_url, title)
        except Exception:  # pragma: no cover - cache write is best-effort
            pass
        return series_url, title, None

    if not refresh:
        try:
            if db.completeness_recent_miss(key, _MISS_TTL):
                return None, None, "no-match"
        except Exception:  # pragma: no cover - cache read is best-effort
            pass

    failed = False
    answered = False
    for keyword in _search_keywords(folder_name):
        try:
            results = _search(keyword, site)
        except Exception:
            failed = True
            continue
        answered = answered or bool(results)
        hit = _pick(folder_name, results)
        if hit:
            title, url = hit
            series_url = normalize_url(url)
            try:
                db.completeness_store_match(key, series_url, title)
            except Exception:  # pragma: no cover - cache write is best-effort
                logger.debug("completeness: could not cache match for %r", folder_name)
            return series_url, title, None
    if failed:
        return None, None, "search-failed"
    if not answered:
        # Not one result for any keyword: a throttled site answers like that
        # too, so the miss is not remembered for a day
        return None, None, "no-match"
    try:  # remember the miss so the next runs do not search again
        db.completeness_store_miss(key)
    except Exception:  # pragma: no cover - cache write is best-effort
        pass
    return None, None, "no-match"


# ---------------------------------------------------------------------------
# Comparing online episodes against the files on disk
# ---------------------------------------------------------------------------
def _episode_languages(season, episodes=None):
    """{episode url: language labels} from a season's listing, {} when unknown.

    aniworld.to keys its listing by episode URL, s.to by the episode number in
    the season; with ``episodes`` given, numbers are turned into URLs so callers
    can always look up by URL.
    """
    try:
        raw = dict(getattr(season, "episode_languages", None) or {})
    except Exception:  # pragma: no cover - a provider without language badges
        return {}
    if not raw or episodes is None or all(isinstance(key, str) for key in raw):
        return raw
    by_url = {}
    for episode in episodes:
        number = getattr(episode, "season_episode_number", None)
        if number is None:
            number = getattr(episode, "episode_number", None)
        if number in raw:
            by_url[episode.url] = raw[number]
    return by_url


def _coverage(series_url, have, refresh=False):
    """(online episode total, {missing episode URL: languages}) for one series.

    ``have`` is the set of (season, episode) numbers already on disk. The
    mapping from local numbers to online episodes is left to
    ``downloaded_episode_owners`` so absolute vs seasonal numbering lines up the
    same way it does for the "already downloaded" badge and for AutoSync.

    Each missing episode carries the language labels the season listing shows
    for it: an empty list means it is listed but not out yet, ``None`` that the
    provider does not tell. Which of those count as missing depends on the
    language of the copy on disk, so that is decided per folder, not cached.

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
        # Entries from before languages were stored are a plain list: rescrape
        if cached is not None and isinstance(cached[1], dict):
            return cached[0], cached[1], cached[2] or []

    _pace()
    series = resolve_provider(series_url).series_cls(url=series_url)
    total = 0
    missing = {}
    titles = {}
    seasons = []
    numbered = []
    owned = set()
    for index, season in enumerate(series.seasons):
        if index:  # every season is a page of its own
            _pace()
        episodes = season.episodes
        seasons.append((episodes, _episode_languages(season, episodes)))
        numbered.append((getattr(season, "season_number", None), episodes))
    # s.to lists an announced episode without any language badge. When the
    # series shows badges at all, an episode without one is not out yet, even
    # in a season that has nothing but announced episodes so far.
    has_badges = any(languages for _episodes, languages in seasons)
    for episodes, languages in seasons:
        _collect_titles(titles, episodes)
        owners = downloaded_episode_owners(episodes, have, strict=False)
        owned.update(key[0] if isinstance(key, tuple) else key for key in owners)
        downloaded_urls = set(owners.values())
        for episode in episodes:
            total += 1
            if episode.url not in downloaded_urls:
                if languages or has_badges:
                    known = (languages or {}).get(episode.url, ())
                else:
                    known = None  # the provider does not say
                missing[episode.url] = list(known) if known is not None else None
    orphans = orphan_episodes(numbered, have, owned)
    if total:  # an empty scrape is more likely a hiccup than a series with nothing
        try:
            db.completeness_store_coverage(
                series_url, have_sig, total, missing, orphans
            )
        except Exception:  # pragma: no cover - cache write is best-effort
            logger.debug("completeness: could not cache coverage for %s", series_url)
        # The season pages are loaded anyway, keep their episode titles
        _store_titles(series_url, titles)
    return total, missing, orphans


def series_orphans(series, have):
    """orphan_episodes for a loaded series, with its source tags read."""
    url = getattr(series, "url", "") or ""
    if MEDIATHEK_PATTERN.fullmatch(url):
        return []  # broadcasters take episodes down, the files outlive them
    if ARCHIVE_PATTERN.fullmatch(url):
        return []  # an upload is rarely the whole series
    season_lists, owned = [], set()
    for season in series.seasons:
        episodes = season.episodes
        season_lists.append((getattr(season, "season_number", None), episodes))
        owners = downloaded_episode_owners(episodes, have, strict=False)
        owned.update(key[0] if isinstance(key, tuple) else key for key in owners)
    return orphan_episodes(season_lists, have, owned)


def orphan_episodes(seasons, have, owned=frozenset()):
    """Episodes on disk whose number the site does not list at all.

    A library sorted differently from the site (one season of 24 where the site
    has two of 12, or seasons split up after TVDB) leaves files under numbers
    the site does not have. They are listed so the user can see the numbering
    differs, and so AutoSync does not load the "missing" ones a second time.
    Season 0 (specials) and files an online episode owns (``owned``: by
    source tag or either numbering) are left out.
    """
    online = set()
    for season, episodes in seasons:
        if season is None:
            return []  # the listing does not say which season: no verdict
        for episode in episodes:
            # The index from the URL: episode_number can load the episode page
            # on aniworld.to. Files under another numbering the site knows are
            # in ``owned`` already (downloaded_episode_owners matches both).
            number = getattr(episode, "season_episode_number", None)
            online.add(
                (season, number if number is not None else episode.episode_number)
            )
    if not online:
        return []
    found = []
    for key in have:
        season, number = key
        if season == 0 or (season, number) in online:
            continue
        files = have[key] if hasattr(have, "get") else ()
        if files and all(f in owned for f in files):
            continue
        found.append([season, number])
    return sorted(found)


# ---------------------------------------------------------------------------
# Episode titles for the series page
# ---------------------------------------------------------------------------
# The season pages of aniworld.to and s.to list a German and an English title
# per episode. They are kept on disk per series, so the series page can show
# them without loading the site on every visit. Titles rarely change.
_TITLES_TTL = 7 * 24 * 60 * 60
# After a failed fetch the page does not ask the site again for this long
_TITLES_RETRY = 10 * 60
_TITLES_DIR = "episode-titles"
_titles_locks = {}
_titles_locks_guard = threading.Lock()
_titles_failed = {}
_EPISODE_KEY = re.compile(r"/staffel-(\d+)/episode-(\d+)$")
_FILM_KEY = re.compile(r"/filme/film-(\d+)$")


def _titles_dir():
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / _TITLES_DIR


def _titles_file(series_url):
    name = hashlib.sha1(series_url.encode("utf-8"), usedforsecurity=False).hexdigest()
    return _titles_dir() / f"{name}.json"


def episode_key(url):
    """("season", episode) of an episode URL as the series page keys it.

    Seasons are "1".."n", "0" for specials and "films" for films, the same
    keys the page's JavaScript derives from the URLs.
    """
    if not isinstance(url, str):
        return None
    url = url.rstrip("/")
    match = _EPISODE_KEY.search(url)
    if match:
        return str(int(match[1])), int(match[2])
    match = _FILM_KEY.search(url)
    if match:
        return "films", int(match[1])
    return None


def _parsed_title(episode, name):
    """A title the season page already gave, without loading the episode page.

    The episode models load their own page when asked for a title they were not
    given, so the attribute behind the property is read instead.
    """
    for cls in type(episode).__mro__:
        value = getattr(episode, f"_{cls.__name__}__{name}", None)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return None


def _collect_titles(titles, episodes):
    """Add {season: {episode: {"de", "en"}}} of the parsed episodes to titles."""
    for episode in episodes or ():
        key = episode_key(getattr(episode, "url", ""))
        if key is None:
            continue
        de = _parsed_title(episode, "title_de")
        en = _parsed_title(episode, "title_en")
        if de or en:
            titles.setdefault(key[0], {})[str(key[1])] = {"de": de, "en": en}
    return titles


def _store_titles(series_url, titles):
    if not titles:
        return
    path = _titles_file(series_url)
    payload = {"series_url": series_url, "fetched": time.time(), "titles": titles}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:  # pragma: no cover - the titles are a nicety
        logger.debug("completeness: could not cache titles for %s", series_url)
        with contextlib.suppress(OSError, UnboundLocalError):
            os.unlink(tmp)


def _cached_titles(series_url, ttl=_TITLES_TTL):
    """The stored titles while they are younger than ttl, else None."""
    try:
        with open(_titles_file(series_url), encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("series_url") != series_url:
        return None
    fetched = payload.get("fetched")
    titles = payload.get("titles")
    if not isinstance(fetched, (int, float)) or not isinstance(titles, dict):
        return None
    if time.time() - fetched > ttl:
        return None
    return titles


def _fetch_titles(series_url):
    _pace()
    series = resolve_provider(series_url).series_cls(url=series_url)
    titles = {}
    for season in series.seasons:
        _collect_titles(titles, season.episodes)
    return titles


def episode_titles(series_url):
    """{season: {episode: {"de", "en"}}} of one series, from disk or the site.

    Read-only: loads the series and its season pages at most once per TTL. A
    failed fetch raises and is not retried for _TITLES_RETRY seconds.
    """
    cached = _cached_titles(series_url)
    if cached is not None:
        return cached
    with _titles_locks_guard:
        lock = _titles_locks.setdefault(series_url, threading.Lock())
    with lock:
        cached = _cached_titles(series_url)  # another request may have loaded it
        if cached is not None:
            return cached
        failed = _titles_failed.get(series_url)
        if failed is not None and time.monotonic() - failed < _TITLES_RETRY:
            raise RuntimeError("Loading the titles failed a moment ago")
        try:
            titles = _fetch_titles(series_url)
        except Exception:
            _titles_failed[series_url] = time.monotonic()
            raise
        _titles_failed.pop(series_url, None)
        _store_titles(series_url, titles)
        return titles


def pick_title(entry, lang):
    """The title in the UI language ("de" or other), else the other one."""
    if not isinstance(entry, dict):
        return None
    first, second = ("de", "en") if lang == "de" else ("en", "de")
    return entry.get(first) or entry.get(second) or None


_EXTRA_URL = re.compile(r"/(?:filme/|staffel-0/)")


def is_extra_url(url):
    """True for a film or a season-0 special rather than a regular episode."""
    return bool(_EXTRA_URL.search(url or ""))


def split_by_language(missing, languages):
    """Sort missing episodes by whether this copy's language is out yet.

    Returns (loadable, waiting, unreleased): loadable episodes are out in one of
    ``languages`` (or the provider does not say), waiting ones only in other
    languages so far (a dub that lags behind the subtitled release), unreleased
    ones are listed without any language yet.
    """
    if not isinstance(missing, dict):  # no languages known: everything counts
        missing = dict.fromkeys(missing)
    wanted = set(languages or ())
    loadable, waiting, unreleased = [], [], []
    for url, labels in missing.items():
        if labels is None or not wanted:
            loadable.append(url)
        elif not labels:
            unreleased.append(url)
        elif wanted & set(labels):
            loadable.append(url)
        else:
            waiting.append(url)
    return loadable, waiting, unreleased


def _folder_languages(folder):
    """Languages the copy in ``folder`` is held in, the configured one if unknown."""
    from .autosync import detect_languages
    from .settings_store import default_language

    lang_folder = folder.parent.name if paths.lang_separation_enabled() else None
    try:
        found = detect_languages(folder, lang_folder)
    except Exception:  # pragma: no cover - a probe must not break the check
        found = set()
    return found or {default_language()}


_CHECK_SITES = ("aniworld", "sto")


def _root_sites():
    """{custom path id: [sites]} for libraries tied to aniworld.to and/or s.to.

    The order is the one the library lists them in, so "sto,aniworld" searches
    s.to first and falls back to aniworld.to.
    """
    try:
        entries = db.get_custom_paths()
    except Exception:  # pragma: no cover - best-effort read
        return {}
    sites = {}
    for entry in entries:
        named = [part.strip() for part in (entry.get("default_sites") or "").split(",")]
        found = [site for site in named if site in _CHECK_SITES]
        if found:
            sites[entry["id"]] = list(dict.fromkeys(found))
    return sites


def sites_for_path(path_id, sites=None):
    """Sites a folder in the library ``path_id`` is checked against, in order."""
    if sites is None:
        sites = _root_sites()
    return sites.get(path_id) or ["aniworld"]


def _check_roots():
    """Roots worth checking: the download folder and the aniworld/s.to libraries.

    When no custom path names aniworld as its default site, every root is
    checked, as before s.to was supported. Movie libraries are left out otherwise.
    """
    roots = paths.download_roots()
    sites = _root_sites()
    if not any("aniworld" in found for found in sites.values()):
        return roots  # as before s.to was supported: no anime library, check all
    return [root for root in roots if root[1] is None or root[1] in sites]


def _folder_site(folder):
    """First site a title folder is checked against, by its library (tests, tools)."""
    for _name, path_id, root in paths.download_roots():
        if Path(folder).parent == Path(root) or Path(folder).parent.parent == Path(
            root
        ):
            return sites_for_path(path_id)[0]
    return "aniworld"


def _title_folders(roots=None):
    """Every title folder on disk with a human label for where it sits.

    Without ``roots``: the roots worth checking, plus folders elsewhere that the
    user tied to a series by hand (an s.to series in another library).
    """
    if roots is not None:
        return _folders_in(roots)
    checked = _check_roots()
    found = _folders_in(checked)
    others = [root for root in paths.download_roots() if root not in checked]
    if others:
        try:
            manual = set(db.all_folder_matches())
        except Exception:  # pragma: no cover - best-effort read
            manual = set()
        if manual:
            found += [item for item in _folders_in(others) if item[0].name in manual]
    return found


def _folders_in(roots):
    separated = paths.lang_separation_enabled()
    found = []
    for root_name, path_id, root in roots:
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
                    found.append((folder, label, path_id))
    return found


# ---------------------------------------------------------------------------
# Running a check
# ---------------------------------------------------------------------------
def _is_manual(folder_name):
    try:
        return db.get_folder_match(folder_name) is not None
    except Exception:  # pragma: no cover - best-effort read
        return False


def _is_excluded(series_url):
    try:
        return db.is_autosync_excluded(series_url)
    except Exception:  # pragma: no cover - best-effort read
        return False


def _check_folder(folder, where, refresh=False, sites=None, cached_files=False):
    """One report row for a single title folder, None to leave it out. Never raises."""
    row = {"folder": folder.name, "where": where, "have": 0}
    try:
        have = episode_files_in_folder(folder, strict=True)
    except Exception:  # pragma: no cover - disk read guard
        logger.exception("completeness: could not read %s", folder)
        return {
            **row,
            "status": "error",
            "reason": "Could not read this folder (see log).",
            "unread": True,
        }
    row["have"] = len(have)
    if not have:
        return None  # no episode files: not a title folder (or nothing to compare)
    if filehealth.enabled():
        try:
            problems = filehealth.folder_problems(
                folder, have, cached_only=cached_files
            )
        except Exception as exc:  # pragma: no cover - a probe must not break the check
            logger.debug("completeness: file check failed for %s: %s", folder, exc)
            problems = []
        from . import ignored_files

        try:
            problems, ignored = ignored_files.split(folder, problems)
        except Exception:  # pragma: no cover - best-effort read
            ignored = []
        if problems:
            row["problems"] = problems
        if ignored:
            row["ignored_files"] = ignored

    sites = sites or [_folder_site(folder)]
    row["site"] = sites[0]
    for site in sites:  # a library on two sites: the second is the fallback
        series_url, matched_title, reason = _match_series_url(
            folder.name, refresh=refresh, site=site
        )
        if series_url:
            row["site"] = site
            break
    if not series_url:
        return {**row, "status": reason or "no-match"}
    row["manual"] = _is_manual(folder.name)
    row["autosync"] = not _is_excluded(series_url)
    row["notify"] = notify_prefs.is_on(series_url)

    try:
        coverage = _coverage(series_url, have, refresh=refresh)
        total, by_url = coverage[0], coverage[1]
        orphans = list(coverage[2] or []) if len(coverage) > 2 else []
    except Exception as exc:
        logger.warning("completeness: loading %s failed: %s", series_url, exc)
        return {
            **row,
            "status": "error",
            "reason": "Loading the series from the site failed (see log).",
        }

    if not total:  # nothing to compare with, so nothing to call complete
        logger.warning("completeness: %s lists no episodes", series_url)
        return {
            **row,
            "status": "error",
            "reason": "The site lists no episodes for this series.",
        }

    languages = _folder_languages(folder) if by_url else set()
    loadable, waiting, unreleased = split_by_language(by_url, languages)
    # Films and season 0 are listed apart: a series is complete without them,
    # and they often belong with the movies or are numbered differently.
    missing = [url for url in loadable if not is_extra_url(url)]
    extras = [url for url in loadable if is_extra_url(url)]
    # Episodes the user ignored count neither as missing nor extra
    from . import ignored_episodes

    missing, ignored_missing = ignored_episodes.split(missing)
    extras, ignored_extras = ignored_episodes.split(extras)
    return {
        **row,
        "series_url": series_url,
        "matched_title": matched_title,
        "online_total": total,
        "languages": sorted(languages),
        "missing": len(missing),
        "missing_episodes": missing,
        "waiting": len(waiting),
        "unreleased": len(unreleased),
        # the URLs too: another library can only stand in for an episode
        # when it is known what that copy lacks (#19)
        "waiting_episodes": waiting,
        "unreleased_episodes": unreleased,
        "extras": extras,
        "ignored_episodes": ignored_missing + ignored_extras,
        "orphans": orphans,
        "status": "complete" if not missing else "incomplete",
    }


def _name(folder):
    return getattr(folder, "name", folder)


def cancel_check():
    """Ask a running check to stop after the current title."""
    if is_running():
        _cancel.set()
        return True
    return False


def _previous_rows():
    with _state_lock:
        previous = _state.get("report")
    if previous is None:
        previous = _load_report()
    return list((previous or {}).get("results") or [])


def run_started(refresh=False, path_ids=None):
    """run_check() for a run announced with mark_started(); never raises.

    A single title being checked right now is waited for. When the run cannot
    begin, the announcement is taken back, or the page would wait forever.
    """
    try:
        run_check(refresh=refresh, path_ids=path_ids, wait=_START_WAIT)
    except RuntimeError as exc:
        logger.info("Completeness check skipped: %s", exc)
        with _state_lock:
            _state["running"] = False
    except Exception:
        logger.exception("Completeness check failed")


def check_days():
    """Days between two automatic checks of the whole library, 0 = never."""
    try:
        return max(0.0, float(os.getenv("ANIWORLD_COMPLETENESS_DAYS", "7") or 7))
    except ValueError:
        return 7.0


def _hours_since(stamp, now):
    try:
        return (now - datetime.fromisoformat(stamp)).total_seconds() / 3600
    except (TypeError, ValueError):
        return None


def check_due(now=None):
    """Whether the whole library should be checked again on its own.

    Only after somebody ran a first check by hand. It waits for the night, but
    no longer than a day: not every machine is on then. A check of any kind
    within the last day, also a cancelled one, puts it off.
    """
    days = check_days()
    if not days or is_running():
        return False
    with _state_lock:
        report = _state.get("report")
    report = report or _load_report() or {}
    now = now or datetime.now().astimezone()
    last = _hours_since(report.get("finished_at"), now)
    if last is None or last < min(24, days * 24):
        return False
    full = _hours_since(report.get("full_at") or report["finished_at"], now)
    if full is None or full < days * 24:
        return False
    return 1 <= now.hour < 6 or full >= days * 24 + 24


def _loop():
    time.sleep(_LOOP_START)  # let the app and the worker settle first
    while True:
        try:
            if check_due():
                logger.info("Completeness check: the regular run starts")
                mark_started()
                run_started()
        except Exception:
            logger.exception("completeness: regular check failed")
        time.sleep(_LOOP_PAUSE)


def ensure_started():
    global _loop_started
    with _state_lock:
        if _loop_started:
            return
        _loop_started = True
    threading.Thread(target=_loop, name="aniworld-check", daemon=True).start()


def run_check(limit=None, refresh=False, path_ids=None, wait=0):
    """Walk the library once and return a report dict. Read-only, no queueing.

    Uses the cached matches and coverage unless ``refresh`` is set, which forces
    a fresh search and scrape for every folder.

    ``path_ids`` checks only those libraries, and a cancelled run
    stops early. In both cases the rows of every title that was not checked
    this time are carried over from the last report, so nothing is lost.
    """
    if not _run_lock.acquire(timeout=wait):
        raise RuntimeError("A completeness check is already running")

    try:
        # A library that is not mounted right now (NFS down, drive missing)
        # must not wipe its rows from the report: they are carried over
        unavailable = [
            name
            for name, _path_id, root in paths.download_roots()
            if _is_away(name, root)
        ]
        folders = _title_folders()
        all_keys = {(_name(folder), where or "") for folder, where, _pid in folders}
        if path_ids:
            wanted = {None if pid in (None, "", 0) else int(pid) for pid in path_ids}
            folders = [f for f in folders if f[2] in wanted]
        if limit:
            folders = folders[:limit]
        checked_keys = set()
        cancelled = False

        with _state_lock:
            _state["running"] = True
            _state["progress"] = {"done": 0, "total": len(folders)}

        rows = []
        previous = {
            (row.get("folder"), row.get("where") or ""): row for row in _previous_rows()
        }
        sites = _root_sites()
        for index, (folder, where, path_id) in enumerate(folders, start=1):
            if _cancel.is_set():
                cancelled = True
                logger.info("Completeness check cancelled after %d title(s)", index - 1)
                break
            row = _check_folder(
                folder, where, refresh=refresh, sites=sites_for_path(path_id, sites)
            )
            checked_keys.add((_name(folder), where or ""))
            if row is not None and row.pop("unread", False):
                # What could not be read now still counts with its last state
                held = previous.get((_name(folder), where or ""))
                row = {**held, "unavailable": True} if held else row
            if row is not None:
                rows.append(row)
            with _state_lock:
                _state["progress"] = {"done": index, "total": len(folders)}

        kept = _rows_of_unavailable_roots(unavailable) if not limit else []
        rows.extend(kept)
        partial = bool(path_ids) or cancelled
        if partial and not limit:
            # titles not checked this time keep their row from the last report
            have = {(r.get("folder"), r.get("where") or "") for r in rows}
            for old in _previous_rows():
                key = (old.get("folder"), old.get("where") or "")
                if key in have or key in checked_keys or key not in all_keys:
                    continue
                if old.get("unavailable") and not any(
                    (old.get("where") or "") == name
                    or (old.get("where") or "").startswith(f"{name} / ")
                    for name in unavailable
                ):
                    old = {k: v for k, v in old.items() if k != "unavailable"}
                rows.append(old)
                have.add(key)
            rows.sort(
                key=lambda r: (
                    (r.get("where") or "").lower(),
                    str(r.get("folder") or "").lower(),
                )
            )
        report = {
            "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "checked": len(rows),
            "complete": sum(1 for r in rows if r["status"] == "complete"),
            "incomplete": sum(1 for r in rows if r["status"] == "incomplete"),
            "missing_episodes": sum(r.get("missing", 0) for r in rows),
            "waiting_episodes": sum(r.get("waiting", 0) for r in rows),
            "unmatched": sum(
                1 for r in rows if r["status"] in ("no-match", "search-failed")
            ),
            "results": rows,
        }
        if partial or limit:  # when everything was checked last
            with _state_lock:
                before = _state.get("report")
            before = before or _load_report() or {}
            full_at = before.get("full_at") or before.get("finished_at")
        else:
            full_at = report["finished_at"]
        if full_at:
            report["full_at"] = full_at
        if cancelled:
            report["cancelled"] = True
        if path_ids:
            report["partial"] = True
        if unavailable:
            report["unavailable_roots"] = unavailable
            report["kept_rows"] = len(kept)
        _recount(report)
        try:
            settle_finished_queue(rows)
        except Exception as exc:  # pragma: no cover - the report matters more
            logger.debug("completeness: could not settle the queue: %s", exc)
        with _state_lock:
            _state["report"] = report
            _state["running"] = False
        _save_report(report)
        try:  # Finish older repairs, then start new ones
            settle_repairs()
            # files of a library that is not mounted cannot be repaired now
            auto_repair([r for r in rows if not r.get("unavailable")])
        except Exception:  # pragma: no cover - the report matters more
            logger.exception("completeness: automatic repair failed")
        logger.info(
            "Completeness check: %d checked, %d incomplete, %d missing episode(s)",
            report["checked"],
            report["incomplete"],
            report["missing_episodes"],
        )
        return report
    finally:
        _cancel.clear()
        with _state_lock:
            _state["running"] = False
        _run_lock.release()


def check_one(folder_name, where=""):
    """Check one title afresh and put its row into the saved report.

    Bypasses the cache for this title only, so a page can be brought up to
    date in seconds instead of re-checking the whole library. Returns the new
    row, None when the folder does not exist (any more).
    """
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError("A completeness check is already running")
    try:
        where = where or ""
        hit = None
        for folder, label, path_id in _title_folders():
            if _name(folder) == folder_name and (label or "") == where:
                hit = (folder, label, path_id)
                break
        if hit is None:
            return None
        folder, label, path_id = hit
        row = _check_folder(
            folder, label, refresh=True, sites=sites_for_path(path_id, _root_sites())
        )
        with _state_lock:
            report = _state.get("report") or _load_report() or {"results": []}
            rows = [
                r
                for r in report.get("results") or []
                if (r.get("folder"), r.get("where") or "") != (folder_name, where)
            ]
            if row is not None:
                rows.append(row)
                rows.sort(
                    key=lambda r: (
                        (r.get("where") or "").lower(),
                        str(r.get("folder") or "").lower(),
                    )
                )
            report = {**report, "results": rows, "checked": len(rows)}
            _recount(report)
            _state["report"] = report
        _save_report(report)
        try:
            settle_finished_queue([row] if row else [])
        except Exception as exc:  # pragma: no cover - the row matters more
            logger.debug("completeness: could not settle the queue: %s", exc)
        return row
    finally:
        _run_lock.release()


def _is_away(name, root):
    """A library that is not there, or whose mount point is suddenly empty.

    Clearing it by hand changes the folder, a drive that comes off does not.
    """
    try:
        if any(root.iterdir()):
            return False
        changed = root.stat().st_mtime
    except OSError:
        return True
    with _state_lock:
        report = _state.get("report")
    report = report or _load_report() or {}
    try:
        since = datetime.fromisoformat(report["finished_at"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return False
    return changed < since and any(
        (row.get("where") or "") == name
        or (row.get("where") or "").startswith(f"{name} / ")
        for row in report.get("results") or []
    )


def _rows_of_unavailable_roots(names):
    """Rows of the last report that belong to a library not mounted now."""
    if not names:
        return []
    with _state_lock:
        previous = _state.get("report")
    if previous is None:
        previous = _load_report()
    kept = []
    for row in (previous or {}).get("results") or []:
        where = row.get("where") or ""
        if any(where == name or where.startswith(f"{name} / ") for name in names):
            kept.append({**row, "unavailable": True})
    if kept:
        logger.warning(
            "completeness: %s not available, kept %d title(s) from the last report",
            ", ".join(names),
            len(kept),
        )
    return kept


def mark_started():
    """Flag a run as started before its thread does, so the first status poll
    right after the request does not see the previous report as the result."""
    with _state_lock:
        _state["running"] = True
        _state["progress"] = {"done": 0, "total": 0}
    _cancel.clear()  # a stop from before this run must not end it


def is_running():
    with _state_lock:
        return _state["running"]


def state():
    """Current running flag, progress and the last finished report."""
    with _state_lock:
        if _state["report"] is None and not _state["running"]:
            _state["report"] = _load_report()
        report = _state["report"]
    # The bell always reflects the stored preference, also after a
    # restart or while a check runs; the report itself is not rewritten
    if report and report.get("results"):
        muted = notify_prefs.muted()
        # The cloud too, a bulk switch during a run must show at once
        try:
            excluded = set(db.excluded_series_urls())
        except Exception:  # pragma: no cover - fall back to the stored value
            excluded = None
        report = {
            **report,
            "results": [
                {
                    **row,
                    "notify": notify_prefs._norm(row.get("series_url")) not in muted,
                    **(
                        {"autosync": normalize_url(row["series_url"]) not in excluded}
                        if excluded is not None
                        else {}
                    ),
                }
                if row.get("series_url")
                else row
                for row in report["results"]
            ],
        }
    if report and report.get("results"):
        report = {**report, "results": _with_queued(report["results"])}
    repairs = _load_repairs()
    with _state_lock:
        return {
            "running": _state["running"],
            "progress": _state["progress"],
            "report": report,
            "auto_repair": repairs["auto"],
            "repairs": [
                {k: r.get(k) for k in ("folder", "where", "file", "episode")}
                for r in repairs["pending"]
            ],
        }


def _queued_by_series():
    """{(series url, language, path id): episode URLs queued or running}."""
    import json as _json

    out = {}
    try:
        with db.session() as conn:
            rows = conn.execute(
                "SELECT series_url, episodes, language, custom_path_id FROM download_queue "
                "WHERE status IN ('queued', 'running')"
            ).fetchall()
    except Exception:  # pragma: no cover - the report matters more
        return out
    for series_url, episodes, language, path_id in rows:
        try:
            items = _json.loads(episodes or "[]")
            key = (normalize_url(series_url or ""), language, path_id)
        except Exception:  # noqa: S112 - one odd row must not hide the rest
            continue
        urls = out.setdefault(key, set())
        for item in items:
            url = item.get("url") if isinstance(item, dict) else item
            if isinstance(url, str):
                urls.add(normalize_url(url))
    return out


def _with_queued(rows):
    """Mark missing episodes that already wait in the queue (#4).

    Per copy like db.active_episode_urls: same series, same library and one of
    the languages of the folder.
    """
    queued = _queued_by_series()
    if not queued:
        return rows
    path_of = {}
    try:
        for name, path_id, _root in paths.download_roots():
            path_of[name] = path_id
    except Exception:  # pragma: no cover - no roots, no match
        logger.debug("completeness: could not list the download roots")
    out = []
    for row in rows:
        urls = None
        if row.get("series_url"):
            where = (row.get("where") or "").split(" / ")[0]
            langs = set(row.get("languages") or ())
            urls = set()
            for (series, language, path_id), items in queued.items():
                if series != normalize_url(row["series_url"]):
                    continue
                if where in path_of and path_id != path_of[where]:
                    continue
                if langs and language not in langs:
                    continue
                urls |= items
        if urls:
            picked = [
                u
                for u in (row.get("missing_episodes") or []) + (row.get("extras") or [])
                if normalize_url(u) in urls
            ]
            if picked:
                row = {**row, "queued_episodes": picked}
        out.append(row)
    return out


def set_many(rows, kind, enabled):
    """The cloud or the bell for many series at once (#3)."""
    urls = {}
    for row in rows:
        url = row.get("series_url")
        if url:
            urls[normalize_url(url)] = (
                row.get("matched_title") or row.get("folder") or ""
            )
    if kind == "cloud":
        for url, title in urls.items():
            if enabled:
                db.remove_autosync_exclusion(series_url=url)
            else:
                db.add_autosync_exclusion(url, title)
        field = "autosync"
    else:
        notify_prefs.set_many(urls, enabled)
        field = "notify"
    with _state_lock:
        report = _state.get("report") or {}
        for row in report.get("results") or []:
            if row.get("series_url") and normalize_url(row["series_url"]) in urls:
                row[field] = bool(enabled)
    if report:
        _save_report(report)
    return len(urls)


def clear_cache():
    """Drop every cached match and coverage row so the next run rescrapes."""
    db.completeness_clear_cache()


def set_match(folder_name, series_url, title=""):
    """Tie a folder to a series by hand and refresh its row in the last report."""
    series_url = normalize_url(series_url)
    db.set_folder_match(folder_name, series_url, title)
    _refresh_row(folder_name)
    return series_url


def clear_match(folder_name):
    db.remove_folder_match(folder_name)
    _refresh_row(folder_name)


def set_autosync(series_url, enabled, title=""):
    """The cloud toggle: AutoSync on or off for one series."""
    if enabled:
        db.remove_autosync_exclusion(series_url=series_url)
    else:
        db.add_autosync_exclusion(series_url, title)
    with _state_lock:
        report = _state.get("report") or {}
        for row in report.get("results") or []:
            if row.get("series_url") == series_url:
                row["autosync"] = bool(enabled)
    if report:
        _save_report(report)


def set_notify(series_url, enabled):
    """The bell toggle, mirrored into the last report."""
    series_url = normalize_url(series_url)
    with _state_lock:
        report = _state.get("report") or {}
        for row in report.get("results") or []:
            if row.get("series_url") == series_url:
                row["notify"] = bool(enabled)
    if report:
        _save_report(report)


def _refresh_row(folder_name, where=None):
    """Re-check one folder so the report shows a new match straight away.

    ``where`` picks the library when two hold a folder of that name. Files are
    only judged from the probe cache here: this runs inside a web request.
    """
    with _state_lock:
        if _state["report"] is None and not _state["running"]:
            _state["report"] = _load_report()
        report = _state.get("report")
        rows = (report or {}).get("results") or []
        index = next(
            (
                i
                for i, row in enumerate(rows)
                if row.get("folder") == folder_name
                and (where is None or (row.get("where") or "") == where)
            ),
            None,
        )
    if index is None:
        return
    # Every root, not only the checked ones: the row may come from a report
    # saved before a path was left out, or point at a hand-matched folder.
    for folder, label, path_id in _title_folders(paths.download_roots()):
        if folder.name == folder_name and (where is None or (label or "") == where):
            row = _check_folder(
                folder, label, sites=sites_for_path(path_id), cached_files=True
            )
            break
    else:
        row = None  # the folder is gone: drop its row
    with _state_lock:
        old = (report or {}).get("results") or []
        old = old[index] if index < len(old) else {}
    if row is None and not any(
        root.is_dir() for _n, _i, root in paths.download_roots()
    ):
        return  # nothing is mounted: the folder is not gone, just out of sight
    if (
        row is not None
        and row.get("status") in ("error", "search-failed")
        and old.get("series_url")
    ):
        # The site hiccuped right after a download: keep what the report knew,
        # only the files on disk are taken over.
        row = {
            **{k: v for k, v in old.items() if k not in ("problems", "ignored_files")},
            **{k: row[k] for k in ("have", "problems", "ignored_files") if k in row},
        }
    with _state_lock:
        if _state.get("report") is not report:
            return
        rows = report["results"]
        if (
            index >= len(rows)
            or rows[index].get("folder") != folder_name
            or (where is not None and (rows[index].get("where") or "") != where)
        ):
            return
        if row is None:
            del rows[index]
        else:
            rows[index] = row
        report["checked"] = len(rows)
        _recount(report)
    _save_report(report)


def refresh_series(series_url):
    """Bring the report rows of one series up to date after a download.

    The report is only as fresh as the last check. Without this a folder that
    got its last episode since then keeps showing "1 missing" and its button
    answers "nothing to queue". Returns how many rows were refreshed.
    """
    if not series_url:
        return 0
    wanted = normalize_url(str(series_url)).rstrip("/")
    with _state_lock:
        if _state["running"]:
            return 0  # the running check rewrites every row anyway
        if _state["report"] is None:
            _state["report"] = _load_report()
        rows = (_state.get("report") or {}).get("results") or []
        hits = [
            (row.get("folder"), row.get("where") or "")
            for row in rows
            if row.get("series_url")
            and normalize_url(str(row["series_url"])).rstrip("/") == wanted
        ]
    for folder, where in hits:
        _refresh_row(folder, where)
    return len(hits)


_EPISODE_KEY = re.compile(r"/staffel-(\d+)/episode-(\d+)")


def _episode_sort_key(url):
    match = _EPISODE_KEY.search(url or "")
    return (int(match.group(1)), int(match.group(2)), url) if match else (10**6, 0, url)


def _restore_elsewhere(row):
    moved = row.pop("elsewhere", None)
    if not moved:
        return
    row["missing_episodes"] = sorted(
        set(row.get("missing_episodes") or []) | set(moved), key=_episode_sort_key
    )
    row["missing"] = len(row["missing_episodes"])
    if row.get("status") in ("complete", "incomplete"):
        row["status"] = "incomplete" if row["missing"] else "complete"


def _lacks(row):
    """URLs this copy does not have, None when that is not fully known.

    A library that is away right now still counts with what it held last.
    """
    if row.get("status") not in ("complete", "incomplete"):
        return None
    if (row.get("waiting") and "waiting_episodes" not in row) or (
        row.get("unreleased") and "unreleased_episodes" not in row
    ):
        return None  # a row from before the URLs were kept
    lacks = set(row.get("missing_episodes") or [])
    for key in (
        "extras",
        "waiting_episodes",
        "unreleased_episodes",
        "ignored_episodes",
    ):
        lacks.update(row.get(key) or [])
    return lacks


def link_libraries(rows):
    """#19: an episode another library has is not missing here.

    Some keep one season of a show in one library and the next in another.
    Episodes on disk in a copy of the same series (same site page, a shared
    language) move from ``missing_episodes`` to ``elsewhere`` ({url: library}),
    so the title is not shown as incomplete and AutoSync does not load it a
    second time. Safe to run again on the same rows.
    """
    for row in rows:
        _restore_elsewhere(row)
    by_series = {}
    for row in rows:
        if row.get("series_url") and row.get("status") in ("complete", "incomplete"):
            by_series.setdefault(row["series_url"], []).append(row)
    for group in by_series.values():
        if len(group) < 2:
            continue
        lacks = [(other, _lacks(other)) for other in group]
        for row in group:
            if not row.get("missing_episodes"):
                continue
            mine = set(row.get("languages") or [])
            elsewhere = {}
            for url in row["missing_episodes"]:
                for other, other_lacks in lacks:
                    if other is row or other_lacks is None or url in other_lacks:
                        continue
                    theirs = set(other.get("languages") or [])
                    if mine and theirs and not mine & theirs:
                        continue  # a copy in another language does not count
                    elsewhere[url] = other.get("where") or ""
                    break
            if elsewhere:
                row["elsewhere"] = elsewhere
                row["missing_episodes"] = [
                    url for url in row["missing_episodes"] if url not in elsewhere
                ]
                row["missing"] = len(row["missing_episodes"])
                row["status"] = "incomplete" if row["missing"] else "complete"


def elsewhere_urls(folder_name, where):
    """Episode URLs of one copy that another library holds (see link_libraries)."""
    row = _report_row(folder_name, where) or {}
    return set((row.get("elsewhere") or {}).keys())


def _recount(report):
    rows = report.get("results") or []
    link_libraries(rows)
    report["complete"] = sum(1 for r in rows if r.get("status") == "complete")
    report["incomplete"] = sum(1 for r in rows if r.get("status") == "incomplete")
    report["unmatched"] = sum(
        1 for r in rows if r.get("status") in ("no-match", "search-failed")
    )
    report["missing_episodes"] = sum(r.get("missing") or 0 for r in rows)
    report["waiting_episodes"] = sum(r.get("waiting") or 0 for r in rows)
    report["problem_titles"] = sum(1 for r in rows if r.get("problems"))


_SIDECAR_SUFFIXES = (".nfo", "-thumb.jpg", ".srt", ".ass")


class StaleReport(LookupError):
    """The file changed since the check: the report no longer describes it."""


_delete_lock = threading.Lock()


def _other_video_with_stem(target):
    from .library import VIDEO_EXTENSIONS

    stem = target.with_suffix("").name
    for sibling in target.parent.iterdir():
        if (
            sibling != target
            and sibling.suffix.lower() in VIDEO_EXTENSIONS
            and sibling.with_suffix("").name == stem
        ):
            return True
    return False


def delete_reported_file(folder_name, where, name):
    """Delete one file the last check reported as broken or duplicate.

    Only a file named in the saved report row of that folder qualifies, and only
    while it is still the file the check saw (same size and mtime). A broken
    file is probed again first; a duplicate is only deleted while another copy
    of that episode is still there. Sidecars (.nfo, thumbnail, subtitles of the
    same name) go with it unless another video shares that name. Returns the
    deleted path. Raises LookupError (StaleReport when the report is outdated).
    """
    from .library import VIDEO_EXTENSIONS

    with _delete_lock:
        with _state_lock:
            if _state["report"] is None and not _state["running"]:
                _state["report"] = _load_report()
            rows = ((_state.get("report") or {}).get("results")) or []
            row = next(
                (
                    r
                    for r in rows
                    if r.get("folder") == folder_name
                    and (r.get("where") or "") == (where or "")
                ),
                None,
            )
        problem, item = filehealth.find_reported((row or {}).get("problems"), name)
        if item is None:
            raise LookupError("This file is not in the report")

        for folder, label, _path_id in _title_folders(paths.download_roots()):
            if folder.name == folder_name and (label or "") == (where or ""):
                break
        else:
            raise LookupError("The folder is gone")
        base = folder.resolve()
        target = (folder / name).resolve()
        if target == base or base not in target.parents:
            raise LookupError("This file is outside the title folder")
        if target.suffix.lower() not in VIDEO_EXTENSIONS or not target.is_file():
            raise LookupError("The file is gone already")

        info = target.stat()
        if (
            item.get("size") != info.st_size
            or abs((item.get("mtime") or 0) - info.st_mtime) > 1
        ):
            _refresh_row(folder_name, where or "")
            raise StaleReport("The file changed since the check; check again")
        if problem.get("kind") == "broken":
            if problem.get("reason") != "short" and not filehealth.still_broken(target):
                db.file_health_forget(target)
                _refresh_row(folder_name, where or "")
                raise StaleReport("The file reads fine now; check again")
        else:
            others = [
                (folder / other["file"]).resolve()
                for other in problem.get("files") or []
                if other.get("file") != name
            ]
            if not any(other.is_file() for other in others):
                raise StaleReport("This is the last copy of the episode")
            if not any(_reads_ok(_probe_fresh(other)) for other in others):
                raise StaleReport("The other copy cannot be played, keep this one")

        target.unlink()
        if not _other_video_with_stem(target):
            stem = target.with_suffix("")
            for suffix in _SIDECAR_SUFFIXES:
                sidecar = Path(f"{stem}{suffix}")
                if sidecar.is_file():
                    try:
                        sidecar.unlink()
                    except OSError:  # pragma: no cover - a leftover sidecar is harmless
                        pass
        try:
            db.file_health_forget(target)
        except Exception:  # pragma: no cover - cache cleanup is best-effort
            pass
        logger.info("completeness: deleted reported file %s", target)
    try:
        _refresh_row(folder_name, where or "")
    except Exception as exc:  # pragma: no cover - the file is gone either way
        logger.debug("completeness: refresh after delete failed: %s", exc)
    return str(target)


_EPISODE_URL_RE = re.compile(r"/staffel-(\d+)/episode-(\d+)")


def settle_finished_queue(rows):
    """Queue rows whose failed episodes are on disk by now count as done.

    After a check the report knows which library folder belongs to which
    series. A failed (or partly failed) download whose missing episodes were
    fetched later, by a retry or by hand, would otherwise keep its red label and
    retry button. Films and other URLs without season/episode are never
    settled: they cannot be matched to a file. Returns the settled queue ids.
    """
    folders = {}
    wanted = {
        (row.get("series_url"), row.get("folder"), row.get("where") or "")
        for row in rows
        if row.get("series_url")
    }
    if not wanted:
        return []
    for folder, label, _path_id in _title_folders(paths.download_roots()):
        for series_url, name, where in wanted:
            if folder.name == name and (label or "") == where:
                folders.setdefault(series_url, []).append(folder)

    settled = []
    for item in db.queue_items_with_errors():
        try:
            errors = json.loads(item.get("errors") or "[]")
        except ValueError:
            continue
        keys = []
        for error in errors if isinstance(errors, list) else []:
            match = _EPISODE_URL_RE.search(str((error or {}).get("url") or ""))
            if not match:
                keys = None
                break
            keys.append((int(match.group(1)), int(match.group(2))))
        if not keys or item.get("series_url") not in folders:
            continue
        have = set()
        for folder in folders[item["series_url"]]:
            try:
                have.update(episode_files_in_folder(folder))
            except OSError:
                continue
        if all(key in have for key in keys):
            db.settle_queue_item(item["id"])
            settled.append(item["id"])
    if settled:
        logger.info(
            "completeness: %d finished download(s) are complete on disk now",
            len(settled),
        )
    return settled


# ---------------------------------------------------------------------------
# Queue everything that is missing, across all titles
# ---------------------------------------------------------------------------

_bulk_lock = threading.Lock()
BULK_MAX_TITLES = 60


def _missing_titles():
    with _state_lock:
        if _state["report"] is None and not _state["running"]:
            _state["report"] = _load_report()
        rows = list(((_state.get("report") or {}).get("results")) or [])
    titles = []
    for row in rows:
        urls = [u for u in row.get("missing_episodes") or [] if isinstance(u, str)]
        # a library that was not mounted at the last check has no target now
        if row.get("series_url") and urls and not row.get("unavailable"):
            titles.append(
                {
                    "folder": row.get("folder"),
                    "where": row.get("where") or "",
                    "title": row.get("matched_title") or row.get("folder"),
                    "missing": len(urls),
                    "urls": urls,
                }
            )
    titles.sort(key=lambda entry: (-entry["missing"], str(entry["title"]).lower()))
    return titles


def missing_overview():
    """What "queue everything missing" would queue: exactly the episodes the
    report lists as missing in each folder's language (no films or specials)."""
    titles = _missing_titles()
    shown = titles[:BULK_MAX_TITLES]
    return {
        "titles": [{k: v for k, v in t.items() if k != "urls"} for t in shown],
        "episodes": sum(t["missing"] for t in shown),
        "skipped": len(titles) - len(shown),
    }


def queue_all_missing(progress=None, only=None):
    """Queue the missing episodes of every title in the report.

    ``only`` limits it to these (folder, where) pairs, picked on the page.

    Each title goes through the same path as its own "queue missing" button
    with exactly the episodes the report lists, so ignored episodes, the
    folder's language and the duplicate check all apply. One failing title
    does not stop the rest. ``progress(done, total, title)`` is called
    before each title.
    """
    from . import autosync

    if not _bulk_lock.acquire(blocking=False):
        raise RuntimeError("Already queueing")
    try:
        titles = _missing_titles()
        if only is not None:
            titles = [t for t in titles if (t["folder"], t["where"]) in only]
        results = []
        queued = 0
        batch = titles[:BULK_MAX_TITLES]
        for index, entry in enumerate(batch):
            if progress:
                progress(index, len(batch), entry["title"])
            result = {"folder": entry["folder"], "where": entry["where"], "queued": 0}
            try:
                _pace()
                row = autosync.queue_missing(
                    entry["folder"], entry["where"] or None, entry["urls"]
                )
                if row.get("status") == "queued":
                    result["queued"] = int(row.get("episodes") or 0)
                    queued += result["queued"]
                else:
                    result["reason"] = row.get("reason") or row.get("status")
            except Exception as exc:
                result["error"] = str(exc)
            results.append(result)
        if progress:
            progress(len(batch), len(batch), "")
        return {
            "queued": queued,
            "titles": sum(1 for r in results if r["queued"]),
            "skipped": max(0, len(titles) - BULK_MAX_TITLES),
            "results": results,
        }
    finally:
        _bulk_lock.release()


# The web UI runs "queue everything missing" as a background job: with the
# pacing between titles it takes minutes, far longer than a request should.
_bulk_job_lock = threading.Lock()
_bulk_job = {
    "running": False,
    "done": 0,
    "total": 0,
    "current": "",
    "result": None,
    "error": None,
    "started_at": None,
    "finished_at": None,
}


def queue_all_status():
    with _bulk_job_lock:
        return dict(_bulk_job)


def start_queue_all_missing(only=None):
    """Start queue_all_missing in a background thread. Raises RuntimeError
    when it is already running."""
    with _bulk_job_lock:
        if _bulk_job["running"] or _bulk_lock.locked():
            raise RuntimeError("Already queueing")
        _bulk_job.update(
            running=True,
            done=0,
            total=0,
            current="",
            result=None,
            error=None,
            started_at=time.time(),
            finished_at=None,
        )

    def progress(done, total, title):
        with _bulk_job_lock:
            _bulk_job.update(done=done, total=total, current=title or "")

    def run():
        result = error = None
        try:
            result = queue_all_missing(progress, only)
        except Exception as exc:
            logger.exception("completeness: queueing everything missing failed")
            error = str(exc) or exc.__class__.__name__
        with _bulk_job_lock:
            _bulk_job.update(
                running=False,
                current="",
                result=result,
                error=error,
                finished_at=time.time(),
            )

    threading.Thread(target=run, name="aniworld-queue-all", daemon=True).start()
    return queue_all_status()


# ---------------------------------------------------------------------------
# Download a broken file again
# ---------------------------------------------------------------------------
#
# The broken file is moved aside (same name plus REPAIR_SUFFIX, which no
# library scans), the episode is queued, and only once a readable file arrived
# the old one is deleted. If the download does not work out, the old file goes
# back. Nothing is deleted before there is something better.

REPAIR_SUFFIX = ".defekt"
REPAIR_FILE = "homelab_repairs.json"
AUTO_REPAIR_MAX = 5  # per check
_repair_lock = threading.Lock()


def _repair_path():
    return _report_path().with_name(REPAIR_FILE)


def _load_repairs():
    try:
        data = json.loads(_repair_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    pending = data.get("pending")
    tried = data.get("tried")
    return {
        "auto": data.get("auto", True) is not False,
        "pending": pending if isinstance(pending, list) else [],
        # path -> unix time of the last automatic attempt
        "tried": tried if isinstance(tried, dict) else {},
    }


def _save_repairs(data):
    path = _repair_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def auto_repair_enabled():
    return _load_repairs()["auto"]


def set_auto_repair(enabled):
    with _repair_lock:
        data = _load_repairs()
        data["auto"] = bool(enabled)
        _save_repairs(data)


def pending_repairs():
    return [
        {k: r.get(k) for k in ("folder", "where", "file", "episode")}
        for r in _load_repairs()["pending"]
    ]


def _report_row(folder_name, where):
    with _state_lock:
        if _state["report"] is None and not _state["running"]:
            _state["report"] = _load_report()
        rows = ((_state.get("report") or {}).get("results")) or []
        return next(
            (
                dict(r)
                for r in rows
                if r.get("folder") == folder_name
                and (r.get("where") or "") == (where or "")
            ),
            None,
        )


def _drop_problem(folder_name, where, name):
    """Take one file out of the saved report row (it is being replaced)."""
    with _state_lock:
        report = _state.get("report")
        for row in (report or {}).get("results") or []:
            if row.get("folder") != folder_name or (row.get("where") or "") != where:
                continue
            row["problems"] = [
                p
                for p in row.get("problems") or []
                if not (p.get("kind") == "broken" and p.get("file") == name)
            ]
        if report:
            _recount(report)
    if report:
        _save_report(report)


def _forget_repair(backup):
    with _repair_lock:
        data = _load_repairs()
        data["pending"] = [r for r in data["pending"] if r.get("backup") != str(backup)]
        _save_repairs(data)


def ignore_reported_file(folder_name, where, name, ignore=True):
    """Ignore (or judge again) one file the check reported as broken (#22)."""
    from . import ignored_files

    where = where or ""
    row = _report_row(folder_name, where)
    if row is None:
        raise LookupError("This title is not in the report")
    if ignore:
        problem, item = filehealth.find_reported(row.get("problems"), name)
        if item is None or problem.get("kind") != "broken":
            raise LookupError("This file is not reported as broken")
    elif name not in (row.get("ignored_files") or []):
        raise LookupError("This file is not ignored")
    for folder, label, _path_id in _title_folders(paths.download_roots()):
        if folder.name == folder_name and (label or "") == where:
            break
    else:
        raise LookupError("The folder is gone")
    base = folder.resolve()
    target = (folder / name).resolve()
    if target == base or base not in target.parents or not target.is_file():
        raise LookupError("This file is not in the title folder")
    ignored_files.set_ignored(folder / name, ignore)
    _refresh_row(folder_name, where)


def repair_reported_file(folder_name, where, name):
    """Queue a fresh download for a file the last check reported as broken.

    Same safety rules as deleting one: the file must be named in the saved
    report, unchanged since the check, and still broken on a fresh probe. The
    episode is the one the file name says (season and episode), nothing is
    guessed. The old file is only moved aside here, and the repair is written
    down before that so a crash never leaves it unknown. Returns
    {"episode", "url"}. Raises LookupError (StaleReport when outdated).
    """
    from . import autosync
    from .library import VIDEO_EXTENSIONS

    where = where or ""
    with _delete_lock:
        row = _report_row(folder_name, where)
        problem, item = filehealth.find_reported((row or {}).get("problems"), name)
        if item is None or problem.get("kind") != "broken":
            raise LookupError("This file is not reported as broken")
        if not row.get("series_url"):
            raise LookupError("This folder is not matched to a series yet")

        for folder, label, _path_id in _title_folders(paths.download_roots()):
            if folder.name == folder_name and (label or "") == where:
                break
        else:
            raise LookupError("The folder is gone")
        base = folder.resolve()
        target = (folder / name).resolve()
        if target == base or base not in target.parents:
            raise LookupError("This file is outside the title folder")
        if target.suffix.lower() not in VIDEO_EXTENSIONS or not target.is_file():
            raise LookupError("The file is gone already")
        marker = EPISODE_RE.search(target.name)
        if not marker or int(marker.group(1)) == 0:
            raise LookupError("Only numbered episodes can be downloaded again")
        if len(episode_keys(target.name)) > 1:
            raise LookupError("A file with several episodes is not downloaded again")
        key = int(marker.group(1)), int(marker.group(2))
        url = normalize_url(
            f"{str(row['series_url']).rstrip('/')}/staffel-{key[0]}/episode-{key[1]}"
        )
        info = target.stat()
        if (
            item.get("size") != info.st_size
            or abs((item.get("mtime") or 0) - info.st_mtime) > 1
        ):
            raise StaleReport("The file changed since the check; check again")
        if problem.get("reason") != "short" and not filehealth.still_broken(target):
            db.file_health_forget(target)
            raise StaleReport("The file reads fine now; check again")

        backup = target.with_name(target.name + REPAIR_SUFFIX)
        if backup.exists():
            raise LookupError("This file is being downloaded again already")
        with _repair_lock:
            data = _load_repairs()
            data["pending"].append(
                {
                    "folder": folder_name,
                    "where": where,
                    "file": name,
                    "episode": problem.get("episode"),
                    "original": str(target),
                    "backup": str(backup),
                    "folder_path": str(folder),
                    "url": url,
                    "key": list(key),
                    "reason": problem.get("reason"),
                    "old_duration": problem.get("duration") or item.get("duration"),
                    "since": datetime.now(UTC).isoformat(timespec="seconds"),
                }
            )
            _save_repairs(data)
        try:
            os.rename(target, backup)
            # only this one episode; the queue refuses it if the site does not
            # list it for the folder's language or numbers it differently
            queued = autosync.queue_missing(
                folder_name, where or None, [url], source="repair"
            )
            if queued.get("status") != "queued":
                raise LookupError(
                    queued.get("reason")
                    or "This episode is not available online in the folder's language"
                )
        except BaseException:
            # nothing was queued: the old file goes straight back
            if backup.exists() and not target.exists():
                os.rename(backup, target)
            _forget_repair(backup)
            raise
        _drop_problem(folder_name, where, name)
        logger.info("completeness: %s is downloaded again (%s)", target, url)
        return {"episode": problem.get("episode"), "url": url}


def _probe_fresh(path):
    try:
        return filehealth.probe(path, fresh=True) or {}
    except Exception:
        return {"error": "probe failed"}


def _duration(path):
    try:
        return float(_probe_fresh(path).get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


def _reads_fine(path):
    """True/False for a file ffprobe could judge, None when it could not."""
    result = _probe_fresh(path)
    if _unjudged(result):
        return None
    return _reads_ok(result)


def repairs_pending():
    """Whether a broken file is moved aside and waits for its replacement."""
    return bool(_load_repairs()["pending"])


def settle_repairs():
    """Finish repairs whose download is over: delete the old file once a
    readable one of at least its length is there, otherwise put the old file
    back. Returns (replaced, restored). Safe to call any time; never raises."""
    replaced = restored = 0
    touched = []
    try:
        with _repair_lock:
            data = _load_repairs()
            if not data["pending"]:
                return 0, 0
            keep = []
            for repair in data["pending"]:
                try:
                    done = _settle_repair(repair)
                except Exception:
                    logger.exception("completeness: could not settle a repair")
                    done = None
                if done is None:
                    keep.append(repair)
                    continue
                touched.append(repair)
                if done:
                    replaced += 1
                else:
                    restored += 1
            data["pending"] = keep
            _save_repairs(data)
    except Exception:  # pragma: no cover - called from the worker loop
        logger.exception("completeness: settling repairs failed")
    if replaced or restored:
        logger.info(
            "completeness: %d broken file(s) replaced, %d put back", replaced, restored
        )
    for repair in touched:  # the report shows the outcome without a new check
        try:
            if not is_running():
                _refresh_row(repair.get("folder"), repair.get("where") or "")
        except Exception:  # pragma: no cover - cosmetic
            logger.debug("completeness: could not refresh %s", repair.get("folder"))
    return replaced, restored


# A new file this much shorter than the old one is no improvement
REPAIR_MIN_SHARE = 0.9


REPAIR_QUEUE_GRACE = 600  # seconds from moving aside to the queued download
REPAIR_GIVE_UP = 14 * 24 * 3600  # a backup that stays invisible this long


def _settle_repair(repair):
    """True: replaced. False: old file is back (or gone). None: undecided."""
    backup = Path(repair["backup"])
    original = Path(repair["original"])
    folder = Path(repair["folder_path"])
    if not backup.exists():
        if original.exists():
            return False  # put back or cleaned up by hand, nothing left to decide
        # Gone from sight but not back: maybe a storage branch is missing.
        # Keep asking for a while instead of forgetting the old file.
        try:
            since = datetime.fromisoformat(repair.get("since") or "").timestamp()
        except ValueError:
            since = 0
        if since and time.time() - since < REPAIR_GIVE_UP:
            return None
        logger.warning("completeness: backup %s stayed missing, giving up", backup)
        return False
    if not folder.is_dir() or not original.parent.is_dir():
        return None
    key = tuple(repair.get("key") or ())
    if len(key) != 2:
        marker = EPISODE_RE.search(original.name)
        if not marker:
            return None
        key = int(marker.group(1)), int(marker.group(2))
    # only a single-episode file can stand in for the one moved aside
    files = [
        f
        for f in episode_files_in_folder(folder).get(key, [])
        if len(episode_keys(f.name)) == 1
    ]
    active = db.episode_url_active(repair.get("url") or "")
    if not files and active:
        return None  # still downloading, no need to probe anything yet
    if not files:
        try:
            since = datetime.fromisoformat(repair.get("since") or "").timestamp()
        except ValueError:
            since = 0
        if since and time.time() - since < REPAIR_QUEUE_GRACE:
            return None  # moved aside a moment ago, its download is being queued
    if not filehealth.available():
        return None  # cannot judge the files right now
    old_probe = _probe_fresh(backup)
    if _unjudged(old_probe):
        return None  # a failed probe must never make the old file look empty
    old_length = max(
        float(old_probe.get("duration") or 0),
        float(repair.get("old_duration") or 0),
    )
    if repair.get("reason") not in (None, "short") and _reads_ok(old_probe):
        # It was reported unreadable but reads fine now: it was a storage
        # hiccup, not a broken file. Keep it, whatever was downloaded.
        if active:
            return None
        os.replace(backup, original)
        return False
    undecided = False
    for path in files:
        fine = _reads_fine(path)
        if fine is None:
            undecided = True
        elif fine and _duration(path) >= old_length * REPAIR_MIN_SHARE:
            backup.unlink()
            return True
    if undecided or active:
        return None
    # The download is over and nothing at least as good arrived: the old file
    # goes back, also over a new one that is shorter or does not read.
    os.replace(backup, original)
    return False


def _unjudged(result):
    error = (result or {}).get("error")
    return (
        error in filehealth._UNKNOWN
        or error == "probe failed"
        or (error and filehealth.is_io_error(error))
    )


def _reads_ok(result):
    return bool(
        not result.get("error")
        and result.get("has_video")
        and result.get("has_audio")
        and float(result.get("duration") or 0) > 0
    )


AUTO_REPAIR_PAUSE = 7 * 24 * 3600  # one automatic attempt per file and week


def auto_repair(rows):
    """After a check: download clearly broken files again, a few per run.

    Only files ffprobe cannot read or that lack video or audio; "probably cut
    off" is a guess from the neighbours' length and stays a manual decision.
    Only in folders tied to their series by hand or by an earlier button
    press, never on a loose search match. Each file gets one attempt a week.
    """
    if not auto_repair_enabled():
        return 0
    now = time.time()
    started = 0
    for row in list(rows):
        folder_name = row.get("folder")
        if not row.get("series_url") or not (
            row.get("manual") or db.get_folder_match(folder_name)
        ):
            continue
        for problem in list(row.get("problems") or []):
            if started >= AUTO_REPAIR_MAX:
                return started
            if problem.get("kind") != "broken" or problem.get("reason") == "short":
                continue
            if len(episode_keys(Path(problem.get("file") or "").name)) > 1:
                continue  # never downloaded again one by one
            token = f"{folder_name}|{row.get('where') or ''}|{problem.get('file')}"
            with _repair_lock:
                data = _load_repairs()
                last = data["tried"].get(token) or 0
                if now - last < AUTO_REPAIR_PAUSE:
                    continue
                data["tried"] = {
                    k: v
                    for k, v in data["tried"].items()
                    if now - (v or 0) < 4 * AUTO_REPAIR_PAUSE
                }
                _save_repairs(data)
            try:
                repair_reported_file(
                    folder_name, row.get("where") or "", problem.get("file")
                )
                started += 1
                with _repair_lock:
                    data = _load_repairs()
                    data["tried"][token] = now
                    _save_repairs(data)
            except Exception as exc:
                logger.info(
                    "completeness: no automatic repair for %s: %s",
                    problem.get("file"),
                    exc,
                )
    return started
