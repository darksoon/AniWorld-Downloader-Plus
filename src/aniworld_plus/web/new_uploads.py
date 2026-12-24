"""Which watched films were just uploaded somewhere.

The search for better copies asks about most films once a week. Moflix and
MegaKino publish what they uploaded last, so a film on one of those lists is
worth a look at the next run already. A list only says that there is something
new: whether it is better is still measured by ``library_upgrades``.
"""

from __future__ import annotations

import json
import os
import re
from html import unescape
from pathlib import Path

from ..logger import get_logger

logger = get_logger(__name__)

_SEEN_FILE = "new-uploads-seen.json"


def _moflix():
    """The 50 latest uploads, old films included."""
    from ..search import _imdb_field, _moflix_json

    data = _moflix_json("/api/v1/channel/now-playing")
    items = ((data.get("channel") or data).get("content") or {}).get("data") or []
    return [
        {
            "key": f"{item.get('id')}:{(item.get('primary_video') or {}).get('id')}",
            "title": str(item["name"]),
            "year": int(item.get("year") or 0),
            **_imdb_field(item),
        }
        for item in items
        if isinstance(item, dict) and item.get("name") and not item.get("is_series")
    ]


def _megakino():
    """The news feed: about 100 titles, one month."""
    from ..search import _fetch_megakino_page

    page, _base = _fetch_megakino_page("/rss.xml")
    found = []
    for item in re.findall(r"<item\b[^>]*>(.*?)</item>", page, re.DOTALL):

        def field(tag, item=item):
            match = re.search(rf"<{tag}>(.*?)</{tag}>", item, re.DOTALL)
            text = re.sub(r"^<!\[CDATA\[|\]\]>$", "", match[1].strip()) if match else ""
            return unescape(text).strip()

        if field("title") and field("link"):
            number = re.search(r"/(\d+)-", field("link"))
            found.append(
                {
                    # the domain changes now and then, the number stays
                    "key": f"{number[1] if number else field('link')}"
                    f":{field('pubDate')}",
                    "title": field("title"),
                    "year": 0,
                }
            )
    return found


FEEDS = {"moflix": _moflix, "megakino": _megakino}


def _path():
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / _SEEN_FILE


def _load_seen():
    try:
        seen = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(seen, dict):
        return {}
    return {site: keys for site, keys in seen.items() if isinstance(keys, list)}


def _is_film(detail, upload):
    from .library_upgrades import _titles_fit

    if detail.get("imdb") and upload.get("imdb_id"):
        return detail["imdb"] == upload["imdb_id"]
    fit = _titles_fit(detail.get("titles") or [], upload["title"])
    if not fit:
        return False
    if upload["year"] and detail.get("year"):
        return abs(upload["year"] - detail["year"]) <= (0 if fit == "part" else 1)
    return True  # a needless search at worst


def fresh(films):
    """{entry id: [(site, key), ...]} of the films uploaded since the last look.

    ``films`` maps entry ids to their details. The second value goes to
    ``remember`` once the films were searched.
    """
    from ..playwright.captcha import without_captcha

    seen = _load_seen()
    current, hits = {}, {}
    if not films:
        return hits, current
    for site, load in FEEDS.items():
        try:
            with without_captcha():
                uploads = load()
        except Exception as exc:
            logger.info("new uploads: %s gave no list: %s", site, exc)
            continue
        if not uploads:
            logger.info("new uploads: the list of %s is empty", site)
            continue
        current[site] = [upload["key"] for upload in uploads]
        known = set(seen.get(site) or ())
        for upload in uploads:
            if upload["key"] in known:
                continue
            for entry_id, detail in films.items():
                if _is_film(detail, upload):
                    hits.setdefault(entry_id, []).append((site, upload["key"]))
    if hits:
        logger.info("new uploads: %d watched film(s) are on the lists", len(hits))
    return hits, current


def remember(current, open_hits=()):
    """Save what was on the lists, except uploads whose film is still to be searched."""
    if not current:
        return
    waiting = {hit for hits in open_hits for hit in hits}
    seen = _load_seen()
    for site, keys in current.items():
        seen[site] = [key for key in keys if (site, key) not in waiting]
    path = _path()
    temp = path.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(seen), encoding="utf-8")
        os.replace(temp, path)
    except OSError as exc:
        logger.warning("new uploads: could not save the list: %s", exc)
