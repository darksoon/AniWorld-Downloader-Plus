"""German films and series people uploaded to the Internet Archive.

Anyone can upload there and nobody checks it. Pornography, Nazi propaganda and
Holocaust denial are among the most downloaded German videos, so every search
leaves them out, and nothing is ever listed by popularity alone.
"""

import re
import threading
import time
from html import unescape
from os.path import commonprefix
from typing import NamedTuple
from urllib.parse import quote

from ...logger import get_logger

logger = get_logger(__name__)

SITE = "https://archive.org"
CACHE_SECONDS = 600
CACHE_ENTRIES = 40
MIN_SECONDS = 120  # shorter files next to longer ones are trailers and intros

# Beginnings of words that no title, subject or address may have
BLOCKED = (
    *("sex", "porn", "porno", "erotik", "erotisch", "erotic", "fick", "fuck"),
    *("titten", "vagina", "schulmädchen", "schulmadchen", "schulmaedchen", "orgasm"),
    *("hausfrauen", "schwedinnen", "nackt", "nude", "xxx", "fsk18", "hardcore"),
    *("steeger", "hofbauer", "swinger", "bordell", "stripte", "altersporn"),
    *("holocaust", "auschwitz", "gaskammer", "nsdap", "reichsparteitag", "hitler"),
    *("goebbels", "wochenschau", "propaganda", "rassen", "nationalsozial", "jüdisch"),
    *("juden", "jude", "zionis", "wehrmacht", "waffenss", "himmler", "reichsführer"),
    *(
        "napola",
        "reimigration",
        "umvolkung",
        "walendy",
        "zündel",
        "zuendel",
        "morgenthau",
        "ganser",
        "roeder",
        "nwo",
        "amalek",
    ),
    *("kriegsmarine", "luftwaffe", "expresszeitung", "kabale", "ausländer raus"),
    *("verschwörung", "impf", "chemtrail", "reichsbürger", "qanon"),
)
_BLOCKED_RE = re.compile(
    r"(?<![^\W_])(?:" + "|".join(map(re.escape, BLOCKED)) + r")"
    # Longer names, and the series of uploads they belong to
    r"|letzte schlacht|sa-mann|der sieg des glaubens|triumph des willens"
    r"|deutschland erwacht|deutschland den deutschen|(?:für|fuer|gegen|um) deutschland\b|jud süß|jud suess|hans westmar|hitlerjunge",
    re.IGNORECASE,
)
_NOT = (
    "-access-restricted-item:true AND -title:(porn* OR sex* OR erotik* OR erotisch*"
    " OR holocaust* OR auschwitz* OR nsdap* OR hitler* OR *wochenschau OR dws"
    " OR propaganda) AND -subject:(porn* OR sex* OR erotik* OR erotic* OR nsdap"
    " OR propaganda OR holocaust* OR nationalsozialismus OR wochenschau)"
)
# What was made under the Nazis needs more context than a poster can give
FORBIDDEN_YEARS = range(1933, 1946)
_GERMAN = "(language:(ger OR deu OR german OR deutsch) OR title:deutsch)"
_FIELDS = ("identifier", "title", "year", "language", "subject")

VIDEO = (".mp4", ".mkv", ".avi", ".m4v", ".mpg", ".mpeg", ".webm", ".mov", ".ogv")

# What an uploader adds to the name of a film or series
_NOTE_RE = re.compile(
    r"\s*[\[(](?=[^\])]*(?:deutsch|german|ger\b|\bde\b|dub\b|rip\b|vhs|dvd|web|blu|"
    r"\d{3,4}p|\d{3,4}x\d{3,4}|\d+m|unvollst|incomplete|komplett|remaster|stummfilm|zeichentrick|"
    r"restored|subtitles|untertitel))[^\])]*[\])]",
    re.IGNORECASE,
)
_TAIL_RE = re.compile(
    r"(?i)(?:\s*[-–|,]\s*|\s+)(?:zeichentrick(?:serie|film)?|deutsch|german(?: dub(?:bed)?)?"
    r"|ganzer film|full movie|(?:vhs|dvd|tv|web)[ -]?rip|hd|\d{3,4}p)\s*$"
)
_YEAR_RE = re.compile(r"(?<!\d)((?:18[89]|19\d|20\d)\d)(?!\d)")
_EPISODE_RES = (
    re.compile(r"(?i)(?<![a-z0-9])s(\d{1,2})[ ._-]*e(\d{1,3})(?!\d)"),
    re.compile(
        r"(?i)staffel[ ._-]*(\d{1,2})\W+(?:folge|episode)[ ._-]*(\d{1,3})(?!\d)"
    ),
    re.compile(r"(?<!\d)(\d{1,2})x(\d{2,3})(?!\d)"),
)
_NUMBER_RES = (
    re.compile(r"(?i)(?<![a-z])(?:folge|episode|teil|part|ep|e)[ ._-]*(\d{1,3})(?!\d)"),
    re.compile(r"^\W*(\d{1,3})(?=[ ._-]|$)"),
)


class File(NamedTuple):
    name: str  # as the site has it, with its folder
    title: str
    season: int
    number: int
    seconds: int
    size: int


class Item(NamedTuple):
    identifier: str
    title: str
    year: int | None
    description: str
    files: tuple


_cache = {}
_lock = threading.Lock()


def _get(path, params=None):
    from ...config import GLOBAL_SESSION

    response = GLOBAL_SESSION.get(
        f"{SITE}/{path}",
        params=params,
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
            "User-Agent": "aniworld-plus",
        },
        timeout=30,
    )
    response.raise_for_status()
    answer = response.json()
    if not isinstance(answer, dict):
        raise ValueError("The Internet Archive sent no usable answer")  # noqa: TRY004
    return answer


def _kept(name, fetch):
    with _lock:
        entry = _cache.get(name)
        if entry and time.monotonic() - entry[0] < CACHE_SECONDS:
            return entry[1]
    value = fetch()
    with _lock:
        _cache.pop(name, None)
        _cache[name] = (time.monotonic(), value)
        while len(_cache) > CACHE_ENTRIES:
            del _cache[next(iter(_cache))]
    return value


def _text(value):
    """Fields hold a text or a list of them."""
    parts = value if isinstance(value, list) else [value]
    return " ".join(str(part) for part in parts if part)


def blocked(*texts):
    return any(_BLOCKED_RE.search(re.sub(r"[._]+", " ", text)) for text in texts)


def title_and_year(title, year=None):
    """("Samurai Pizza Cats", None) for "Samurai Pizza Cats (Deutsch, Unvollständig)"."""
    text = " ".join(unescape(title).split())
    found = re.match(r"^((?:18[89]|19\d|20[0-4])\d)\s*[-–:]?\s+(?=\S)", text)
    if found:  # "1944 - Der kleine Muck"
        text = text[found.end() :]
    text = _NOTE_RE.sub("", text)
    text = re.split(r"(?<=.{6})\s*/\s*(?=[^\W\d_]{3})", text)[0]
    inner = re.search(r"\s*[\[(][^\])]*?(?<!\d)((?:18[89]|19\d|20\d)\d)\W*[\])]", text)
    if inner:
        text = text[: inner.start()] + text[inner.end() :]
    while (shorter := _TAIL_RE.sub("", text)) != text and len(shorter) > 2:
        text = shorter
    named = (inner or found or [None, None])[1]
    if not named:
        listed = _YEAR_RE.search(str(year or ""))
        named = listed[1] if listed else None
    return text.strip(" -–|·:") or title, int(named) if named else None


def search(words, limit=60):
    """Titles with all these words, the most downloaded first."""
    # In lower case, "OR" and "NOT" are words and no operators
    words = re.findall(r"[^\W_]+", words.lower())
    if not words:
        return []
    return _ask(f"title:({' AND '.join(words)})", limit)


def browse(query, limit=60):
    return _ask(query, limit)


def _ask(query, limit):
    params = [
        ("q", f"{query} AND mediatype:movies AND {_GERMAN} AND {_NOT}"),
        ("rows", str(min(limit * 2, 200))),
        ("output", "json"),
        ("sort[]", "downloads desc"),
        *(("fl[]", field) for field in _FIELDS),
    ]
    answer = _kept(("search", query, limit), lambda: _get("advancedsearch.php", params))
    docs = (answer.get("response") or {}).get("docs")
    if not isinstance(docs, list):
        raise ValueError("The Internet Archive sent no usable list")  # noqa: TRY004
    hits = []
    for doc in docs:
        identifier, title = _text(doc.get("identifier")), _text(doc.get("title"))
        if not re.fullmatch(r"[\w.-]+", identifier) or not title:
            continue
        if blocked(title, identifier, _text(doc.get("subject"))):
            continue
        name, year = title_and_year(title, doc.get("year"))
        if year in FORBIDDEN_YEARS:
            continue
        hits.append({"identifier": identifier, "title": name, "year": year})
    return hits[:limit]


def item(identifier):
    """The videos of one upload, or ValueError when there are none."""
    return _kept(("item", identifier), lambda: _item(identifier))


def _item(identifier):
    answer = _get(f"metadata/{identifier}")
    about = answer.get("metadata") or {}
    title = _text(about.get("title")) or identifier
    if not about or answer.get("is_dark"):
        raise ValueError(f"No longer in the Internet Archive: {identifier}")
    if blocked(title, identifier, _text(about.get("subject"))):
        raise ValueError("This upload is blocked")
    name, year = title_and_year(title, about.get("year") or about.get("date"))
    if year in FORBIDDEN_YEARS:
        raise ValueError("This upload is blocked")
    # The files know their season; two seasons then share one folder
    name = re.sub(r"(?i)[\s,–-]*\b(?:staffel|season)\s*\d+$", "", name) or name
    description = re.sub(r"<[^>]*>", " ", _text(about.get("description")))
    return Item(
        identifier=identifier,
        title=name,
        year=year,
        description=" ".join(unescape(description).split())[:1500],
        files=tuple(_number(_videos(answer.get("files") or []), name)),
    )


def _seconds(value):
    """ "1198.76" or "1:02:03"."""
    try:
        total = 0.0
        for part in str(value or 0).split(":"):
            total = total * 60 + float(part)
        return int(total)
    except ValueError:
        return 0


def _videos(files):
    """[(name, seconds, size)], one per video: the uploaded file, not its copies."""
    found = {}
    for entry in files:
        name = str(entry.get("name") or "")
        if not name.lower().endswith(VIDEO) or entry.get("private") == "true":
            continue
        try:
            size = int(entry.get("size") or 0)
        except ValueError:
            size = 0
        own = entry.get("source") == "original"
        stem = re.sub(r"(?i)(?:\.ia|_512kb)?\.\w+$", "", name)
        rank = (own, size)
        if stem not in found or rank > found[stem][0]:
            found[stem] = (rank, (name, _seconds(entry.get("length")), size))
    videos = [video for _rank, video in found.values()]
    if any(seconds >= MIN_SECONDS for _name, seconds, _size in videos):
        # A length the site does not know is no reason to drop a file
        videos = [v for v in videos if v[1] >= MIN_SECONDS or not v[1]]
    return videos


def _natural(text):
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", text)]


def _read_number(stem):
    """(season, number, rest of the name) or None."""
    for pattern in _EPISODE_RES:
        found = pattern.search(stem)
        if found:
            return int(found[1]), int(found[2]), stem[found.end() :]
    for pattern in _NUMBER_RES:
        found = pattern.search(stem)
        if found:
            return 1, int(found[1]), stem[found.end() :]
    return None


def _number(videos, series):
    """Files with the numbers of their names, or simply counted.

    Numbers only count when every file has one of its own.
    """
    videos = sorted(videos, key=lambda video: _natural(video[0]))
    stems = [re.sub(r"\.\w+$", "", v[0].rsplit("/", 1)[-1]) for v in videos]
    read = [_read_number(stem) for stem in stems]
    if None in read:  # "ewedm_01_die_welt_entsteht": count from where they differ
        shared = len(commonprefix(stems).rstrip("0123456789"))
        read = [_read_number(stem[shared:]) for stem in stems]
    places = {entry[:2] for entry in read if entry}
    trusted = len(places) == len(videos)
    files = []
    for count, (video, stem, entry) in enumerate(
        zip(videos, stems, read, strict=True), 1
    ):
        season, number, rest = entry if trusted else (1, count, stem)
        title = re.sub(r"[\s_]+", " ", rest).strip(" -–._|:")
        if title.casefold().startswith(series.casefold()):
            title = title[len(series) :].strip(" -–._|:") or title
        files.append(File(video[0], title, season, number, video[1], video[2]))
    return sorted(files, key=lambda file: (file.season, file.number))


# ---------------------------------------------------------------------------
# Addresses, all of them open on the website as well
# ---------------------------------------------------------------------------
def series_url(identifier):
    return f"{SITE}/details/{identifier}"


def season_url(identifier, season):
    return f"{SITE}/details/{identifier}?staffel={season}"


def file_url(identifier, name):
    return f"{SITE}/details/{identifier}/{quote(name)}"


def video_url(identifier, name):
    return f"{SITE}/download/{identifier}/{quote(name)}"


def poster_url(identifier):
    return f"{SITE}/services/img/{identifier}"
