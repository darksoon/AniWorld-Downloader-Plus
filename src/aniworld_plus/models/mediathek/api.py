"""Programmes of the German public broadcasters, listed by MediathekViewWeb.

MediathekViewWeb (https://mediathekviewweb.de) publishes the list the
MediathekView project collects from ARD, ZDF, ARTE, KiKA and others. Each entry
names plain video files, so there is no hoster and no player in between.
"""

import json
import re
import threading
import time
from typing import NamedTuple
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from ...logger import get_logger

logger = get_logger(__name__)

SITE = "https://mediathekviewweb.de"
PAGE = 1000  # the API never returns more
CACHE_SECONDS = 600
CACHE_ENTRIES = 30
SERIES_PAGES = 6  # "In aller Freundschaft" alone has almost 3000 entries
MIN_SECONDS = 8 * 60  # below that it is a clip, unless it has an episode number

# Broadcasters whose programmes are in German, best source first
CHANNELS = (
    *("ARD", "ZDF", "ONE", "ZDFneo", "ZDFinfo", "3Sat", "ARTE.DE", "KiKA"),
    *("ZDF-tivi", "WDR", "NDR", "BR", "SWR", "MDR", "HR", "RBB", "SR"),
    *("ARD-alpha", "PHOENIX", "Radio Bremen TV", "rbtv", "Funk.net", "ORF", "SRF"),
)
_RANK = {name.lower(): i for i, name in enumerate(CHANNELS)}

# The same programme again for a special audience, or only an excerpt
_VARIANT_RE = re.compile(
    r"(?i)audiodeskription|h(?:ö|oe)rfassung|\(ad\)|geb(?:ä|ae)rdensprache|\((?:dgs|ögs)\)"
    r"|(?:klare|einfache|leichte)r? sprache|originalversion|originalfassung|\(ov\)|\(ome?u\)"
    r"|\((?:eng|fra|nld|tur|ara|ukr|rus|spa|ita|pol)\)|^vorschau\s*:"
    r"|\((?:auf )?(?:englisch|französisch|türkisch|arabisch|russisch|ukrainisch|spanisch"
    r"|italienisch|polnisch|kurdisch|persisch|farsi|dari)\)"
    r"|[\u0400-\u06ff]"  # the whole title in Cyrillic or Arabic letters
    r"|mit untertitel|^trailer\b|\btrailer\s*[:\-–|)]|\btrailer$|\bteaser\b"
)
# "(S03/E06)", at SRF "(Staffel 3, Folge 6)"
_NUMBER_RE = re.compile(
    r"\(\s*S(?:taffel\s+)?(\d{1,4})\s*[/,]\s*(?:E|Folge\s+)(\d{1,4})\s*\)",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\(((?:19|20)\d\d)\)")
# "Title - Spielfilm, Großbritannien/Neuseeland 2023" at ZDF
_SUFFIX_RE = re.compile(r" - [A-ZÄÖÜ]\w*film,? [^-]*\b((?:19|20)\d\d)$")
# "Spielfilm Deutschland/Österreich 2023 ...", "Italienischer Spielfilm von 1976"
_MADE_RE = re.compile(
    r"^\W*(?:[\w-]+ )?(?:[\w-]*(?:film|serie|komödie|märchen|drama|krimi)"
    r"|Dokumentation|Deutschland)\b[^.!?\n]{0,60}?\b((?:19|20)\d\d)\b",
    re.IGNORECASE,
)
# ARTE ends with "– Roman Polanskis Thriller (1974) erhielt ..."
_ARTE_YEAR_RE = re.compile(
    r"[–-] [^–]{0,120}?(?:\(|\bvon |\baus dem Jahr )((?:19|20)\d\d)\b(?!-)"
)


class Programme(NamedTuple):
    channel: str
    topic: str
    title: str  # without the episode number
    season: int | None
    number: int | None
    seconds: int
    year: int | None
    description: str
    page: str
    video: str
    aired: int


_cache = {}
_lock = threading.Lock()


def query(text="", fields=("title", "topic"), min_seconds=None, channel="", pages=1):
    """Ask the API; the newest programmes come first."""
    asked = {
        "queries": [{"fields": list(fields), "query": text}] if text else [],
        "sortBy": "timestamp",
        "sortOrder": "desc",
        "future": False,
        "size": PAGE,
    }
    if channel:
        asked["queries"].append({"fields": ["channel"], "query": channel})
    if min_seconds:
        asked["duration_min"] = min_seconds
    name = json.dumps([asked, pages])
    with _lock:
        kept = _cache.get(name)
        if kept and time.monotonic() - kept[0] < CACHE_SECONDS:
            return kept[1]
    entries, total = _ask({**asked, "offset": 0})
    more = range(PAGE, min(total, pages * PAGE), PAGE)
    if more:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(3) as pool:
            for part, _total in pool.map(lambda o: _ask({**asked, "offset": o}), more):
                entries = entries + part
    found = [p for p in map(_readable, entries) if p]
    with _lock:
        _cache.pop(name, None)
        _cache[name] = (time.monotonic(), found)
        while len(_cache) > CACHE_ENTRIES:
            del _cache[next(iter(_cache))]
    return found


def _ask(body):
    """One page of the list: (entries, number of all entries)."""
    from ...config import GLOBAL_SESSION

    response = GLOBAL_SESSION.post(
        f"{SITE}/api/query",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "text/plain",
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
            "User-Agent": "aniworld-plus",
            "Referer": f"{SITE}/",
        },
        timeout=25,
    )
    response.raise_for_status()
    answer = response.json()
    result = answer.get("result") if isinstance(answer, dict) else None
    if not isinstance(result, dict) or not isinstance(result.get("results"), list):
        raise ValueError("MediathekViewWeb sent no usable list")  # noqa: TRY004
    total = (result.get("queryInfo") or {}).get("totalResults")
    return result["results"], total if isinstance(total, int) else 0


def _readable(entry):
    """One broken entry must not cost the whole list."""
    try:
        return _programme(entry)
    except (AttributeError, TypeError, ValueError) as exc:
        logger.debug("mediathek: entry skipped: %s", exc)
        return None


def _programme(entry):
    """One entry of the list, None when it is not a programme in German."""
    title = " ".join(str(entry.get("title") or "").split())
    topic = " ".join(str(entry.get("topic") or "").split())
    channel = str(entry.get("channel") or "")
    # The first is the best quality; some broadcasters only fill the second
    video = entry.get("url_video_hd") or entry.get("url_video") or ""
    if not (title and topic and channel.lower() in _RANK):
        return None
    if urlsplit(video).scheme not in ("http", "https") or _VARIANT_RE.search(title):
        return None
    numbered = _NUMBER_RE.search(title)
    try:
        seconds = int(entry.get("duration") or 0)
        aired = int(entry.get("timestamp") or 0)
    except (TypeError, ValueError):
        seconds = aired = 0
    if seconds < MIN_SECONDS and not (numbered and seconds >= 120):
        return None
    description = str(entry.get("description") or "").strip()
    year = (
        _YEAR_RE.search(title)
        or _SUFFIX_RE.search(title)
        or _MADE_RE.search(description)
        or (channel.startswith("ARTE") and _ARTE_YEAR_RE.search(description))
    )
    page = str(entry.get("url_website") or "")
    return Programme(
        channel=channel,
        topic=topic,
        title=_plain_title(title, numbered) or topic,
        season=int(numbered[1]) if numbered else None,
        number=int(numbered[2]) if numbered else None,
        seconds=seconds,
        year=int(year[1]) if year else None,
        description=description,
        page=page if urlsplit(page).scheme in ("http", "https") else "",
        video=video,
        aired=aired,
    )


def _plain_title(title, numbered):
    title = _SUFFIX_RE.sub("", _YEAR_RE.sub("", _NUMBER_RE.sub("", title)))
    if numbered:  # "Folge 18: Herzflimmern" next to the number 6 confuses
        title = re.sub(r"^Folge \d+\s*:\s*(?=\S)", "", title)
    return re.sub(r"\s+", " ", title).strip(" -–|·:")


def _better(new, old):
    """The own broadcaster before a repeat elsewhere, files before playlists."""

    def order(programme):
        return (
            ".m3u8" in programme.video,
            _RANK[programme.channel.lower()],
            -programme.aired,
        )

    return order(new) < order(old)


def key(text):
    """Titles compared without case, punctuation and spacing."""
    return re.sub(r"[\W_]+", "", text.casefold())


def searchable(text):
    """The words the site can look for: none with an "ā" in it, no lone dash."""
    return " ".join(w for w in text.split() if key(w) and max(w) <= "\xff")


def best(programmes, identity):
    """One programme per identity, in the order they came."""
    kept = {}
    for programme in programmes:
        name = identity(programme)
        if name not in kept or _better(programme, kept[name]):
            kept[name] = programme
    return list(kept.values())


def _words(programme):
    own = {key(word) for word in programme.title.split()}
    return (own - {key(word) for word in programme.topic.split()} - {""}) or own


def _different(one, other):
    """Two programmes, not the same one listed twice with other wording."""
    a, b = _words(one), _words(other)
    return len(a & b) * 2 < min(len(a), len(b))


def shared_numbers(programmes):
    """Numbers a broadcaster gave to several programmes, as (topic, S, E).

    "ZDFinfo Doku" calls four documentaries S01/E01: no number to go by.
    """
    seen, shared = {}, set()
    for p in programmes:
        if p.number is None:
            continue
        name = (key(p.topic), p.season, p.number)
        others = seen.setdefault((name, p.channel), [])
        if any(_different(p, other) for other in others):
            shared.add(name)
        others.append(p)
    return shared


def day(programme):
    return time.strftime("%Y-%m-%d", time.gmtime(programme.aired))


def same_names(programmes):
    """(topic, title) keys a broadcaster uses for programmes of several days.

    Every episode of "Rote Rosen" is just called "Rote Rosen"; the description
    tells them apart. The same film shown again keeps its description.
    """
    seen, several = {}, set()
    for p in programmes:
        name = (key(p.topic), key(p.title))
        first = seen.setdefault((name, p.channel), p)
        if day(first) != day(p) and first.description != p.description:
            several.add(name)
    return several


def episodes_of(topic):
    """The numbered episodes of a series, sorted."""
    wanted = key(topic)
    found = [
        p
        for p in query(topic, fields=("topic",), pages=SERIES_PAGES)
        if p.number is not None and key(p.topic) == wanted
    ]
    shared = shared_numbers(found)
    found = [p for p in found if (wanted, p.season, p.number) not in shared]
    return sorted(
        best(found, lambda p: (p.season, p.number)), key=lambda p: (p.season, p.number)
    )


def single(topic, title, date=None):
    """A programme without a number, looked up again by its names."""
    wanted = (key(topic), key(title))
    words = searchable(title)
    found = [
        p
        for p in query(
            words or topic,
            fields=("title",) if words else ("topic",),
            pages=SERIES_PAGES if date else 1,
        )
        if (key(p.topic), key(p.title)) == wanted and date in (None, day(p))
    ]
    return best(found, lambda p: wanted)[0] if found else None


# ---------------------------------------------------------------------------
# Addresses: they open the same search on the website, and name the programme
# ---------------------------------------------------------------------------
def series_url(topic, season=None, number=None):
    parts = {"query": f"#{topic.replace(' ', ',')}", "sendung": topic}
    if season is not None:
        parts["staffel"] = season
    if number is not None:
        parts["folge"] = number
    return f"{SITE}/#{urlencode(parts, quote_via=quote)}"


def single_url(topic, title, date=None):
    parts = {"query": f"+{title.replace(' ', ',')}", "titel": title, "thema": topic}
    if date:
        parts["datum"] = date
    return f"{SITE}/#{urlencode(parts, quote_via=quote)}"


def place(url):
    """What a series address and those of its episodes have in common."""
    given = parse_url(url)
    if "sendung" in given:
        return f"/sendung/{key(given['sendung'])}"
    names = [key(given.get(part, "")) for part in ("thema", "titel", "datum")]
    return "/titel/" + "/".join(names)


def parse_url(url):
    """``{"sendung": …, "staffel": …, "folge": …}`` or ``{"titel": …, "thema": …}``."""
    given = {k: v[0] for k, v in parse_qs(urlsplit(url).fragment).items()}
    for name in ("staffel", "folge"):
        if name in given:
            given[name] = int(given[name])
    return given


# ---------------------------------------------------------------------------
# Pictures: the list has none, the broadcaster's page names one
# ---------------------------------------------------------------------------
_OG_IMAGE_RE = re.compile(
    r"<meta\b[^<>]{0,500}property=[\"']og:image[\"'][^<>]{0,900}>", re.IGNORECASE
)
_pictures = {}
PICTURE_SECONDS = 6  # for all pictures of one page of results


def picture(page):
    """The preview picture of a programme's page, "" without one."""
    from html import unescape

    from ...config import GLOBAL_SESSION

    if not page:
        return ""
    if page in _pictures:
        return _pictures[page]
    address = ""
    try:
        response = GLOBAL_SESSION.get(
            page, headers={"Accept-Encoding": "gzip, deflate"}, timeout=8
        )
        tag = _OG_IMAGE_RE.search(response.text)
        found = re.search(r"content=[\"']([^\"']+)", tag[0]) if tag else None
        address = unescape(found[1]) if found else ""
        if urlsplit(address).scheme != "https":
            address = ""
    except Exception as exc:
        logger.debug("mediathek: no picture on %s: %s", page, exc)
        return ""  # asked again next time
    if len(_pictures) > 2000:
        _pictures.clear()
    _pictures[page] = address
    return address


def pictures(programmes, limit=60):
    """{page: picture} of these programmes, asked for side by side."""
    from concurrent.futures import ThreadPoolExecutor, wait

    pages = list(dict.fromkeys(p.page for p in programmes if p.page))
    known = {page: _pictures[page] for page in pages if page in _pictures}
    pool = ThreadPoolExecutor(8)
    asked = {
        page: pool.submit(picture, page)
        for page in [page for page in pages if page not in known][:limit]
    }
    # A slow broadcaster must not hold up the search, its picture stays blank
    done, _late = wait(asked.values(), timeout=PICTURE_SECONDS)
    pool.shutdown(wait=False, cancel_futures=True)
    return known | {page: job.result() for page, job in asked.items() if job in done}
