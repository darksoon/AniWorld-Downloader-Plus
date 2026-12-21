"""The full aniworld.to catalogue, kept locally for instant matching.

aniworld.to lists every series on one page (/animes), each with its other
names (Japanese, German, short forms) in a data-search attribute. Fetching it
once a day lets the library's "match" box suggest series as you type without
asking the site each time, and lets the completeness check match folders named
after an alternative title ("Tensei Shitara Slime") without any search.
"""

import html
import json
import os
import re
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from ..config import GLOBAL_SESSION
from ..logger import get_logger

logger = get_logger(__name__)

CATALOG_URL = "https://aniworld.to/animes"
SERIES_BASE = "https://aniworld.to/anime/stream/"
_TTL = 24 * 60 * 60
_RETRY_AFTER_FAILURE = 10 * 60
_FILE = "aniworld-catalog.json"
# Bumped when parse() changes, so a saved copy built by an older parser is
# refreshed at once instead of up to a day later
_VERSION = 2

_ITEM = re.compile(
    r'<li class="series-item"\s+data-search="([^"]*)">\s*'
    r'<a href="/anime/(?:stream/)?([^"/]+)">([^<]*)</a>',
    re.DOTALL,
)

_lock = threading.Lock()
_entries = None  # list of {"title", "url", "keys"}
_loaded_at = 0.0
_failed_at = 0.0


def loose_key(text):
    """Letters and digits only, so "Online_" and "Online?" compare equal."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", text.lower().replace("&", "and"))


def _split_names(title, search):
    """The names in a data-search attribute.

    The site writes "<title> <first alias>, <second alias>, ...": the title and
    the first alias share one chunk, separated only by a space. Splitting at
    commas alone lost that first alias (often the German title, "Yunas
    Geisterhaus"), so the title's words are peeled off the first chunk.
    """
    title_key = loose_key(title)
    joined = ""
    rest = None
    # Peel the title off the whole string first: a title with a comma of its
    # own ("So I'm a Spider, So What?") would otherwise be cut in half
    for word in re.finditer(r"\S+", search):
        joined += loose_key(word.group())
        if joined == title_key:
            rest = search[word.end() :]
            break
        if not title_key.startswith(joined):
            break
    if rest is None:
        return [chunk.strip() for chunk in search.split(",")]
    return [chunk.strip() for chunk in rest.split(",") if chunk.strip()]


def parse(page):
    """Catalogue entries from the /animes page."""
    entries = []
    seen = set()
    for search, slug, title in _ITEM.findall(page):
        title = html.unescape(title).strip()
        if not title or slug in seen:
            continue
        seen.add(slug)
        names = [title, *_split_names(title, html.unescape(search))]
        keys = sorted({key for key in (loose_key(name) for name in names) if key})
        entries.append({"title": title, "url": SERIES_BASE + slug, "keys": keys})
    return entries


def _path():
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / _FILE


def _load_file():
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        entries = data["entries"]
        if isinstance(entries, list) and all(isinstance(e, dict) for e in entries):
            if data.get("version") != _VERSION:
                return entries, 0.0  # kept as a fallback, refreshed at once
            return entries, float(data.get("fetched_at", 0))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, 0.0


def _save_file(entries, fetched_at):
    try:
        path = _path()
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".catalog.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(
                {"version": _VERSION, "fetched_at": fetched_at, "entries": entries},
                handle,
            )
        os.replace(tmp, path)
    except OSError as exc:  # pragma: no cover - best-effort write
        logger.debug("catalogue: could not save: %s", exc)


def _fetch():
    response = GLOBAL_SESSION.get(CATALOG_URL, timeout=30)
    response.raise_for_status()
    entries = parse(response.text)
    if len(entries) < 100:  # a challenge or error page, not the catalogue
        raise RuntimeError(f"catalogue page held only {len(entries)} series")
    return entries


def entries():
    """The catalogue, refreshed once a day; an older copy when the site fails."""
    global _entries, _loaded_at, _failed_at
    with _lock:
        now = time.time()
        if _entries is None:
            _entries, _loaded_at = _load_file()
        fresh = _entries is not None and now - _loaded_at < _TTL
        if fresh or now - _failed_at < _RETRY_AFTER_FAILURE:
            return _entries or []
        try:
            fetched = _fetch()
        except Exception as exc:
            _failed_at = now
            logger.info("catalogue: could not fetch %s: %s", CATALOG_URL, exc)
            return _entries or []
        _entries, _loaded_at = fetched, now
        _save_file(fetched, now)
        return _entries


def search(keyword, limit=8):
    """Best catalogue hits for what was typed, as [{"title", "url"}]."""
    key = loose_key(keyword)
    if len(key) < 2:
        return []
    words = [loose_key(word) for word in keyword.split()]
    words = [word for word in words if word]
    ranked = []
    for entry in entries():
        title_key = loose_key(entry["title"])
        keys = entry["keys"]
        if key in keys:
            rank = 0
        elif title_key.startswith(key):
            rank = 1
        elif any(k.startswith(key) for k in keys):
            rank = 2
        elif any(key in k for k in keys):
            rank = 3
        elif len(words) > 1 and any(all(w in k for w in words) for k in keys):
            rank = 4
        else:
            continue
        ranked.append((rank, len(entry["title"]), entry["title"], entry["url"]))
    ranked.sort()
    return [{"title": title, "url": url} for _, _, title, url in ranked[:limit]]


def exact_match(names):
    """(title, url) when exactly one series carries one of these names."""
    wanted = {key for key in (loose_key(name) for name in names) if len(key) >= 4}
    if not wanted:
        return None
    hits = {}
    for entry in entries():
        if wanted.intersection(entry["keys"]):
            hits[entry["url"]] = entry["title"]
    if len(hits) != 1:
        return None
    url, title = next(iter(hits.items()))
    return title, url
