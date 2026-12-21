"""Load an episode from the sister site when every hoster of its own site fails.

aniworld.to and s.to both carry many anime. When all hosters of an episode
fail on one of them (a hoster in maintenance, a dead CDN), the same episode is
often still loadable on the other one, sometimes even with a hoster the first
site does not offer for it.

The sister series is found by searching the other site for the title and
keeping the hit with the same IMDb ID, so a namesake is never used. The
episode keeps its usual place and name: the mirror episode is pointed at the
path the original episode would have used.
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


def _search(site, keyword):
    from . import completeness

    try:
        return completeness._site_search(site, keyword) or []
    except Exception as exc:  # network trouble: no mirror this time
        logger.debug("mirror: search on %s failed: %s", site, exc)
        return []


def sister_series_url(series, sister_site, sister_name):
    """URL of the same series on the sister site, None when not found."""
    key = (normalize_url(series.url), sister_site)
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    found = None
    imdb = getattr(series, "imdb", None)
    if imdb:
        seen = set()
        for keyword in (getattr(series, "title_cleaned", None), series.title):
            if not keyword or keyword in seen:
                continue
            seen.add(keyword)
            for hit in _search(sister_site, keyword)[:5]:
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
    with _cache_lock:
        _cache[key] = found
    return found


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
    pin_path(episode, original)
    return episode


def pin_path(episode, original):
    """Make ``episode`` save under ``original``'s folder and file name."""
    base, path = original._base_folder, original._episode_path
    cls = type(episode).__name__
    setattr(episode, f"_{cls}__base_folder", base)
    setattr(episode, f"_{cls}__episode_path", path)
    episode._mirror_source_url = original.url
