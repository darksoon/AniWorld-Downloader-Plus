"""Load an episode from another site when its own site fails or wants a captcha.

aniworld.to and s.to both carry many anime. When all hosters of an episode
fail on one of them (a hoster in maintenance, a dead CDN), the same episode is
often still loadable on the other one, sometimes even with a hoster the first
site does not offer for it.

The sister series is found by searching the other site for the title and
keeping the hit with the same IMDb ID, so a namesake is never used. The
episode keeps its usual place and name: the mirror episode is pointed at the
path the original episode would have used.

A captcha is no failure, somebody can solve it. But as long as another site
hands the episode out without one, nobody has to: the sister site is asked
first, then Moflix (German only, and only when it is switched on).
"""

import os
import re
import threading

from ..logger import get_logger
from ..providers import normalize_url, resolve_provider

logger = get_logger(__name__)

# site name of a provider -> (search key of the sister site, its provider name)
SISTERS = {
    "AniWorld": ("sto", "SerienStream"),
    "SerienStream": ("aniworld", "AniWorld"),
}
_EPISODE = re.compile(r"/staffel-(\d+)/episode-(\d+)/?$")
_ALL_FAILED = "Download failed for all providers"

_cache = {}  # (series url, sister site) -> sister series url or None
_cache_lock = threading.Lock()


def enabled():
    return os.getenv("ANIWORLD_MIRROR_FALLBACK", "1") != "0"


def applies(provider, error):
    """True when a failure of ``provider`` is worth a try on the sister site."""
    return (
        enabled()
        and getattr(provider, "name", None) in SISTERS
        and _ALL_FAILED in str(error)
    )


def avoids_captcha(provider, item):
    """True when another site is worth a look before a captcha is opened."""
    return (
        enabled()
        and getattr(provider, "name", None) in SISTERS
        # a swap was promised the copy that was measured, not another one
        and item.get("source") != "upgrade"
    )


def _search(site, keyword):
    from . import completeness

    try:
        return completeness._site_search(site, keyword) or []
    except Exception as exc:  # network trouble: no mirror this time
        logger.debug("mirror: search on %s failed: %s", site, exc)
        return None


def sister_series_url(series, sister_site, sister_name):
    """URL of the same series on the sister site, None when not found."""
    key = (normalize_url(series.url), sister_site)
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    found = None
    answered = False  # "no twin" is only remembered when a search answered
    imdb = getattr(series, "imdb", None)
    if imdb:
        seen = set()
        for keyword in (getattr(series, "title_cleaned", None), series.title):
            if not keyword or keyword in seen:
                continue
            seen.add(keyword)
            hits = _search(sister_site, keyword)
            if hits is None:
                continue
            answered = True
            for hit in hits[:5]:
                url = hit.get("url")
                if not url:
                    continue
                try:
                    provider = resolve_provider(url)
                    if provider.name != sister_name:
                        continue
                    candidate = provider.series_cls(url=normalize_url(url))
                    if getattr(candidate, "imdb", None) == imdb:
                        found = normalize_url(candidate.url)
                        break
                except Exception as exc:
                    logger.debug("mirror: could not read %s: %s", url, exc)
            if found:
                break
    if found or answered:
        with _cache_lock:
            _cache[key] = found
    return found


_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
# words that say nothing about which episode it is
_STOP = frozenset(
    [
        "der",
        "die",
        "das",
        "den",
        "dem",
        "des",
        "ein",
        "eine",
        "einer",
        "und",
        "oder",
        "im",
        "in",
        "am",
        "an",
        "auf",
        "zu",
        "von",
        "mit",
        "ist",
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "in",
        "on",
        "at",
        "to",
        "is",
        "it",
        "part",
        "teil",
        "episode",
        "folge",
    ]
)
_PLACEHOLDER = re.compile(r"^\s*(episode|folge|ep\.?)\s*\d+\s*$", re.IGNORECASE)


def _words(text):
    """The telling words of a title: folded, without filler and numbers alone."""
    if not text or _PLACEHOLDER.match(text):
        return set()
    folded = text.lower().translate(_FOLD)
    return {w for w in re.sub(r"[^a-z0-9]+", " ", folded).split() if w not in _STOP}


def _same_title(first, second):
    """True when two episode titles name the same episode (rough, word based)."""
    a, b = _words(first), _words(second)
    if not a or not b:
        return None  # nothing to compare
    return len(a & b) / min(len(a), len(b)) >= 0.5


def _titles(episode):
    out = []
    for attr in ("title_de", "title_en"):
        try:
            value = getattr(episode, attr, None)
        except Exception:  # a title that cannot be read decides nothing
            value = None
        if isinstance(value, str) and value.strip():
            out.append(value)
    return out


def same_episode(original, twin):
    """False only when both sites clearly name two different episodes.

    The twin is found by season and number. Sites that count differently
    (a recap episode, a split season) would put another episode under the
    original's name; its title gives that away. All titles of both sides are
    compared crosswise (one site may show the English one as its only title).
    It only rejects when both sides have at least two telling words and no
    pair shares enough of them: two translations of a one-word title
    ("Aufbruch", "Die Abreise") are not proof of a different episode.
    """
    mine, theirs = _titles(original), _titles(twin)
    verdicts = [v for a in mine for b in theirs if (v := _same_title(a, b)) is not None]
    if not verdicts or any(verdicts):
        return True
    rich = lambda titles: any(len(_words(t)) >= 2 for t in titles)
    return not (rich(mine) and rich(theirs))


def _moflix_episode(original, build):
    """The same episode on Moflix, or None."""
    from .settings_store import site_enabled

    match = _EPISODE.search(original.url)
    if (
        not match
        or not site_enabled("moflix")
        or getattr(original, "selected_language", None) != "German Dub"
    ):
        return None
    season, number = map(int, match.groups())
    page = _moflix_series_url(original.series)
    if not page:
        return None
    episode = build(f"{page}/season/{season}/episodes/{number}")
    if not list(episode.available_providers("German Dub")):
        return None
    # Moflix counts like TMDB, so the title has to confirm the number
    listed = resolve_provider(page).season_cls(
        url=page, series=episode, season_number=season
    )
    twin = next((e for e in listed.episodes if e.episode_number == number), None)
    if twin is None or not any(
        _same_title(mine, theirs)
        for mine in _titles(original)
        for theirs in _titles(twin)
    ):
        logger.info("mirror: Moflix does not confirm %s", original.url)
        return None
    pin_path(episode, original)
    return episode


def _moflix_series_url(series):
    key = (normalize_url(series.url), "moflix")
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    imdb = getattr(series, "imdb", None)
    hits = _search("moflix", series.title) if imdb else []
    if hits is None:
        return None  # no answer, ask again next time
    found = next((hit["url"] for hit in hits if hit.get("imdb_id") == imdb), None)
    with _cache_lock:
        _cache[key] = found
    return found


def elsewhere(original, build):
    """The same episode on the other sites, one after the other."""
    for find in (mirror_episode, _moflix_episode):
        try:
            twin = find(original, build)
        except Exception as exc:
            logger.info("mirror: %s for %s: %s", find.__name__, original.url, exc)
            continue
        if twin is not None:
            yield twin


def mirror_episode(original, build):
    """The same episode on the sister site, set to save where ``original`` would.

    ``build(url)`` makes an episode object for a URL (the worker's builder, so
    language, hoster order and library stay the same). Returns None when the
    sister site does not have the series or the episode.
    """
    provider = resolve_provider(original.url)
    sister_site, sister_name = SISTERS[provider.name]
    match = _EPISODE.search(original.url)
    if not match:
        return None  # films and specials are left alone
    season, number = match.groups()
    sister = sister_series_url(original.series, sister_site, sister_name)
    if not sister:
        logger.info("mirror: %s has no twin on %s", original.series.title, sister_site)
        return None
    url = f"{sister}/staffel-{int(season)}/episode-{int(number)}"
    episode = build(url)
    try:
        episode.provider_data  # noqa: B018 - raises when the episode is not there
    except Exception as exc:
        logger.info("mirror: %s not on the sister site: %s", url, exc)
        return None
    if not same_episode(original, episode):
        logger.warning(
            "mirror: %s has another title than %s, the sites count differently",
            url,
            original.url,
        )
        return None
    pin_path(episode, original)
    return episode


def pin_path(episode, original):
    """Make ``episode`` save under ``original``'s folder and file name."""
    base, path = original._base_folder, original._episode_path
    cls = type(episode).__name__
    setattr(episode, f"_{cls}__base_folder", base)
    setattr(episode, f"_{cls}__episode_path", path)
    episode._mirror_source_url = original.url
