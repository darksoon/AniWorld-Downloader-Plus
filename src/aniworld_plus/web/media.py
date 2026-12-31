"""Shared helpers for turning the downloader's models into JSON for the UI."""

import html
import os
import re
from pathlib import Path
from urllib.parse import quote, urlparse

from ..config import LANG_KEY_MAP, LANG_LABELS, SUPPORTED_PROVIDERS
from ..extractors import provider_functions
from ..logger import get_logger
from ..models.common import titles
from ..models.common.titles import (
    FOLDER_UNSAFE,
    folder_matches_title,
)
from . import db, paths

__all__ = ["FOLDER_UNSAFE", "folder_matches_title"]

logger = get_logger(__name__)


WORKING_PROVIDERS = tuple(
    provider
    for provider in SUPPORTED_PROVIDERS
    if f"get_direct_link_from_{provider.lower()}" in provider_functions
)
_PROVIDER_BY_LOWER = {p.lower(): p for p in WORKING_PROVIDERS}


# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------
SITE_LABELS = {
    "aniworld": "AniWorld",
    "sto": "SerienStream",
    "megakino": "MegaKino",
    "mangafire": "MangaFire",
    "htv": "Hanime",
    "hentaitv": "HentaiTV",
    "hentaihaven": "HentaiHaven",
    "kinox": "Kinox",
    "burningseries": "BurningSeries",
    "filmpalast": "FilmPalast",
    "filmo": "Filmo",
    "mediathek": "Mediathek",
    "archive": "Internet Archive",
    "moflix": "Moflix",
}

# Site keys the front-end uses. Custom paths can be the default for any of them.
SITE_KEYS = tuple(SITE_LABELS)

# The order the tabs appear in on the home page, which is not the order the
# keys happen to be declared in above.
SITE_ORDER = (
    "aniworld",
    "sto",
    "burningseries",
    "megakino",
    "moflix",
    "kinox",
    "filmpalast",
    "filmo",
    "mediathek",
    "archive",
    "htv",
    "hentaitv",
    "hentaihaven",
    "mangafire",
)

# These tabs start disabled because of adult content, browser verification or,
# at the Internet Archive, uploads nobody checked. MangaFire changed its site and
# does not work for now.
SITES_OFF_BY_DEFAULT = frozenset(
    {
        "htv",
        "hentaitv",
        "hentaihaven",
        "burningseries",
        "kinox",
        "moflix",
        "archive",
        "mangafire",
    }
)

# Sites that stream from their own player instead of a hoster. Each carries one
# fixed track, so there is no language or hoster to pick in the UI.
SELF_HOSTED_LANGUAGES = {"HentaiTV": "English Sub", "HentaiHaven": "English Sub"}


def normalize_default_sites(value):
    """Validate a default_sites value into a clean CSV of known site keys."""
    raw = value if isinstance(value, (list, tuple)) else str(value or "").split(",")
    seen = []
    for item in raw:
        key = str(item).strip().lower()
        if key in SITE_KEYS and key not in seen:
            seen.append(key)
    return ",".join(seen)


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------
def normalize_image(value):
    """Posters arrive as a string, a dict of sizes or a model object."""
    if not value:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("large", "medium", "small", "url", "href", "src"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate
        for candidate in value.values():
            if isinstance(candidate, str) and candidate:
                return candidate
    return getattr(value, "url", None) or getattr(value, "href", None) or str(value)


def proxy_image(url):
    """Route posters through our own proxy so hotlink protection can't block them."""
    url = normalize_image(url)
    if not url:
        return ""
    return f"/api/proxy-image?url={quote(url, safe='')}"


def absolute_poster(poster, page_url):
    """serienstream.to returns relative poster paths, make them absolute."""
    poster = normalize_image(poster)
    if poster.startswith("/"):
        parsed = urlparse(page_url)
        return f"{parsed.scheme}://{parsed.netloc}{poster}"
    return poster


# ---------------------------------------------------------------------------
# Languages
# ---------------------------------------------------------------------------
BADGE_ORDER = ("German Dub", "German Sub", "English Dub", "English Sub")

# serienstream and friends use plain enum-keyed dicts, burning-series adds subs
_PLAIN_LABELS = {
    ("German", "None"): "German Dub",
    ("Japanese", "German"): "German Sub",
    ("English", "None"): "English Dub",
    ("Japanese", "English"): "English Sub",
}


def _aniworld_label_map():
    labels = {}
    for key, (audio, subtitles) in LANG_KEY_MAP.items():
        label = LANG_LABELS.get(key)
        if label:
            labels[(audio.value, subtitles.value)] = label
    return labels


def provider_map(provider_data, drop_english_sub=False):
    """Map {language label: [provider names]} from a model's provider data."""
    if not provider_data:
        return {}

    result = {}
    if hasattr(provider_data, "_data"):
        # AniWorld exposes a ProviderData object keyed by (Audio, Subtitles)
        labels = _aniworld_label_map()
        for (audio, subtitles), providers in provider_data._data.items():
            label = labels.get((audio.value, subtitles.value))
            if not label or (drop_english_sub and label == "English Sub"):
                continue
            usable = [
                _PROVIDER_BY_LOWER[name.lower()]
                for name in providers
                if name.lower() in _PROVIDER_BY_LOWER
            ]
            if usable:
                result[label] = usable
    else:
        for (audio, subtitles), providers in provider_data.items():
            label = _PLAIN_LABELS.get((audio.value, subtitles.value))
            if not label or (drop_english_sub and label == "English Sub"):
                continue
            usable = [name for name in providers if name in WORKING_PROVIDERS]
            if usable:
                result[label] = usable
    return result


def language_labels(provider_data):
    """Ordered language badges for an episode row."""
    labels = list(provider_map(provider_data))
    order = {label: index for index, label in enumerate(BADGE_ORDER)}
    labels.sort(key=lambda label: (order.get(label, len(order)), label))
    return labels


# ---------------------------------------------------------------------------
# Downloaded episode detection
# ---------------------------------------------------------------------------
# Matched on the filename rather than the naming template so files keep being
# recognised after the template changes.
# One digit ("S1E5") only counts where a word starts: "PS5E1" is no episode.
EPISODE_RE = re.compile(
    r"(?:(?=S\d{2,}E\d{2})|(?<![A-Z0-9]))S(\d+)E(\d+)(?!\d)", re.IGNORECASE
)
# Right after the first marker: more episodes in the same file
# ("S01E01E02", "S01E01-E02") or a range ("S01E01-E03", "S01E01-03").
_MORE_EPISODES_RE = re.compile(r"(?:-?E\d{2,}(?!\d))+", re.IGNORECASE)
# Without an "E" only a short range that ends at a separator counts:
# "-10bit", "-24fps", "-10th" or a date "-02-2024" stay one episode.
_RANGE_END_RE = re.compile(r"-(\d{2,})(?=$|[ ._\])\[]|-(?!\d))")
_MAX_PLAIN_RANGE = 3
_MAX_EPISODES_PER_FILE = 10


def _episode_range(first, last, limit=_MAX_EPISODES_PER_FILE):
    """first..last when that is a believable range, else just first."""
    if first < last and last - first + 1 <= limit:
        return list(range(first, last + 1))
    return [first]


def episode_keys(name):
    """Every (season, episode) a file name covers, [] when it has no marker.

    A double episode counts for both numbers, so the check does not list the
    second one as missing. Only numbers right after the first marker that
    climb by at most a few count, "S01E01-1080p" stays one episode.
    """
    match = EPISODE_RE.search(name)
    if not match:
        return []
    season, first = int(match.group(1)), int(match.group(2))
    rest = name[match.end() :]
    numbers = [first]
    more = _MORE_EPISODES_RE.match(rest)
    if more:
        follow = [int(n) for n in re.findall(r"\d{2,}", more.group(0))]
        if len(follow) == 1 and more.group(0).startswith("-"):
            numbers = _episode_range(first, follow[0])
        else:
            numbers += follow
    else:
        tail = _RANGE_END_RE.match(rest)
        if tail:
            numbers = _episode_range(first, int(tail.group(1)), limit=_MAX_PLAIN_RANGE)
    last = first
    keys = []
    for number in numbers:
        if keys and not (
            last < number and number - first + 1 <= _MAX_EPISODES_PER_FILE
        ):
            break  # not a believable continuation: keep what is sure
        keys.append((season, number))
        last = number
    return keys or [(season, first)]


# FOLDER_UNSAFE, _normalise_title and folder_matches_title now live in
# models.common.titles (imported at the top of this module) so the download
# models can reuse the one matcher. They are re-exported above for the web
# callers and tests that still import them from here.


# Jellyfin, Kodi and Radarr leave these next to the files. They carry the title
# in the library's language, while the folder often has the original one:
# "Ruby Red (2013)" is "Rubinrot" on every German site.
_NFO_NAMES = ("movie.nfo", "tvshow.nfo")
_NFO_TITLE_RE = re.compile(r"<(title|originaltitle|year)>([^<]*)</\1>", re.IGNORECASE)
_NFO_READ_LIMIT = 256 * 1024
# path -> ((mtime_ns, size), names)
_nfo_cache = {}


def nfo_titles(folder):
    """The titles a folder's movie.nfo or tvshow.nfo gives it, year appended."""
    for name in _NFO_NAMES:
        path = os.path.join(folder, name)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = _nfo_cache.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read(_NFO_READ_LIMIT)
        except OSError:
            continue
        fields = {}
        for tag, value in _NFO_TITLE_RE.findall(text):
            fields.setdefault(tag.lower(), html.unescape(value).strip())
        year = fields.get("year", "")
        suffix = f" ({year})" if re.fullmatch(r"\d{4}", year) else ""
        titles = tuple(
            dict.fromkeys(
                fields[tag] + suffix
                for tag in ("title", "originaltitle")
                if fields.get(tag)
            )
        )
        _nfo_cache[path] = (stamp, titles)
        return titles
    return ()


_FOLDER_ID_RE = re.compile(
    r"[\[{(](imdb|tmdb)(?:id)?[-=](tt\d+|\d+)[\])}]", re.IGNORECASE
)
_NFO_IMDB_RE = re.compile(
    r"<imdbid>\s*(tt\d+)|<uniqueid[^>]*type=\"imdb\"[^>]*>\s*(tt\d+)|<id>\s*(tt\d+)",
    re.IGNORECASE,
)
_NFO_TMDB_RE = re.compile(
    r"<tmdbid>\s*(\d+)|<uniqueid[^>]*type=\"tmdb\"[^>]*>\s*(\d+)", re.IGNORECASE
)
_NFO_SET_RE = re.compile(r"<set\b[^>]*>\s*(?:<name>)?([^<]*)", re.IGNORECASE)
_film_ids_cache = {}


def film_ids(folder):
    """{imdb, tmdb, set} of a film folder, empty strings where unknown.

    From movie.nfo, otherwise from an id in the folder's name.
    """
    ids = {"imdb": "", "tmdb": "", "set": ""}
    path = os.path.join(folder, "movie.nfo")
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = _film_ids_cache.get(path)
        if cached and cached[0] == stamp:
            return dict(cached[1])
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read(_NFO_READ_LIMIT)
    except OSError:
        stamp = None
    else:
        for key, pattern in (
            ("imdb", _NFO_IMDB_RE),
            ("tmdb", _NFO_TMDB_RE),
            ("set", _NFO_SET_RE),
        ):
            match = pattern.search(text)
            if match:
                value = next((g for g in match.groups() if g), "")
                ids[key] = html.unescape(value).strip()
    if not os.path.exists(os.path.join(folder, "tvshow.nfo")):
        for kind, number in _FOLDER_ID_RE.findall(os.path.basename(folder)):
            kind = kind.lower()
            if (kind == "imdb") == number.startswith("tt"):
                ids[kind] = ids[kind] or number
    if stamp:
        _film_ids_cache[path] = (stamp, dict(ids))
    return ids


def matched_titles():
    """{folder name: titles} from the completeness check and the user's hand.

    They name the folders no comparison finds: "Kono Suba", "Pet Girl".
    """
    try:
        return db.folder_titles()
    except Exception:  # pragma: no cover - best-effort read
        logger.debug("Could not read the matched folders", exc_info=True)
        return {}


def folders_matched_to(title):
    """Names of the folders that were matched to exactly this title."""
    wanted = titles.normalise_title(title)
    return {
        folder
        for folder, names in matched_titles().items()
        if wanted and any(titles.normalise_title(name) == wanted for name in names)
    }


# Downloads go into these folders as well, not into a second one beside them
titles.known_folders = folders_matched_to


def _title_folders(base, title, matched=()):
    if not base.is_dir():
        return
    try:
        entries = [entry for entry in base.iterdir() if entry.is_dir()]
    except OSError:
        return
    found = [
        entry
        for entry in entries
        if entry.name in matched
        or folder_matches_title(entry.name, title)
        or any(folder_matches_title(name, title) for name in nfo_titles(entry))
    ]
    yield from found or titles.loose_matches(entries, title)


def is_partial_download(path):
    return ".temp_" in path.name or path.stem.endswith((".new", ".convert", ".seg"))


def _all_files(folder, strict):
    def failed(error):
        if strict:
            raise error

    for base, folders, names in os.walk(folder, onerror=failed):
        folders.sort()
        for name in sorted(names):
            yield Path(base, name)


def episode_files_in_folder(folder, strict=False):
    """Completed video files keyed by their season and episode markers.

    ``strict`` raises OSError when a part of the folder cannot be read: its
    episodes would look missing and be loaded again.
    """
    from .library import VIDEO_EXTENSIONS

    found = {}
    for file in _all_files(folder, strict):
        if is_partial_download(file) or file.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        try:
            if not file.is_file():
                continue
        except OSError:
            if strict:
                raise
            continue
        for key in episode_keys(file.name):
            found.setdefault(key, []).append(file)
    return found


def _downloaded_episode_copies(series):
    """Keep each root and language copy separate while resolving numbering."""
    title = (
        getattr(series, "title_cleaned", None) or getattr(series, "title", "") or ""
    ).lower()
    if not title:
        return

    matched = folders_matched_to(title)
    for base in paths.scan_bases():
        for folder in _title_folders(base, title, matched):
            yield episode_files_in_folder(folder)


def downloaded_episodes(series):
    """Set of (season, episode) numbers already on disk for a series."""
    return set().union(*_downloaded_episode_copies(series))


def downloaded_episode_urls(series, episodes):
    """Resolve old/new file numbers per copy before merging downloaded badges."""
    from ..models.common.numbering import downloaded_episode_owners

    found = set()
    for downloaded in _downloaded_episode_copies(series):
        found.update(
            downloaded_episode_owners(episodes, downloaded, strict=False).values()
        )
    return found


def downloaded_titles():
    """What the 'downloaded' badge needs to know.

    ``folders`` are all names (see downloaded_folder_names), ``imdb`` the
    numbers of the films. A site that names the number of a film is compared by
    that alone; only folders without one, ``unnumbered``, still go by title.
    ``shows`` has the seasons on disk, for sites with a page per season.
    """
    names, unnumbered, numbers = set(), set(), set()
    shows = []
    matched = matched_titles()
    for base in paths.scan_bases():
        if not base.is_dir():
            continue
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir():
                continue
            own = {entry.name, *nfo_titles(entry), *matched.get(entry.name, ())}
            names |= own
            seasons = _season_folders(entry)
            if seasons:
                shows.append({"names": sorted(own), "seasons": seasons})
            number = film_ids(entry)["imdb"]
            if number:
                numbers.add(number)
            else:
                unnumbered |= own
    return {
        "folders": sorted(names),
        "unnumbered": sorted(unnumbered),
        "imdb": sorted(numbers),
        "shows": shows,
    }


def _season_folders(folder):
    """The numbers of the season folders in a series folder."""
    from ..models.common.titles import _SEASON_FOLDER_RE

    try:
        with os.scandir(folder) as entries:
            found = [_SEASON_FOLDER_RE.match(e.name) for e in entries if e.is_dir()]
    except OSError:
        return []
    return sorted({int(match[1]) for match in found if match})


def downloaded_folder_names():
    """Every folder in a download root, plus the titles from its .nfo file."""
    return downloaded_titles()["folders"]


def mangafire_format():
    return os.environ.get("ANIWORLD_MANGAFIRE_FORMAT", "jpg")
