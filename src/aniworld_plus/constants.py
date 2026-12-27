"""Plain values the CLI needs before anything else is loaded.

Importing this module has no side effects: it does not read or write the
.env file, open a log file or touch the network. config.py re-exports these
names, so existing ``from .config import ...`` imports keep working.
"""

import re

# Exit codes used by every CLI path.
EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2
EXIT_CANCELLED = 130

ACTION_METHODS = {
    "Download": "download",
    "Watch": "watch",
    "Syncplay": "syncplay",
}

LANG_LABELS = {
    "1": "German Dub",
    "2": "English Sub",
    "3": "German Sub",
    "4": "English Dub",
}

SUPPORTED_PROVIDERS = (
    "VOE",
    "MegaKino",
    "Vidmoly",
    "Vidoza",
    "Doodstream",
    "Filemoon",
    "Gupload",
    "MoflixClick",
    "Mediathek",
    "Archive",
    "Uqload",
    "Vidara",
    "Vixeo",
)

# Sites whose URLs the CLI accepts, as shown in --help.
SUPPORTED_SITES = (
    "aniworld.to",
    "serienstream.to (s.to)",
    "burning-series (bs.to)",
    "filmpalast",
    "filmo",
    "kinox",
    "mediathekviewweb.de (ARD, ZDF, ARTE ...)",
    "archive.org",
    "megakino",
    "moflix-stream.xyz",
    "mangafire.to",
    "hanime.tv",
    "hentai.tv",
    "animeidhentai.com",
    "hentaihaven.xxx",
)

ANIME4K_MODES = ("High", "Low", "Remove")

# Lower-case spellings accepted for -a/--action, mapped to the real choice.
ACTION_ALIASES = {
    "download": "Download",
    "dl": "Download",
    "d": "Download",
    "watch": "Watch",
    "play": "Watch",
    "w": "Watch",
    "syncplay": "Syncplay",
    "sync": "Syncplay",
    "sp": "Syncplay",
}

# Lower-case spellings accepted for -l/--language. Bare "en"/"english" stay
# unmapped on purpose: they could mean English Sub or English Dub.
LANGUAGE_ALIASES = {
    "german-dub": "German Dub",
    "ger-dub": "German Dub",
    "de-dub": "German Dub",
    "deu-dub": "German Dub",
    "dub-de": "German Dub",
    "de": "German Dub",
    "deu": "German Dub",
    "ger": "German Dub",
    "german": "German Dub",
    "german-sub": "German Sub",
    "ger-sub": "German Sub",
    "de-sub": "German Sub",
    "deu-sub": "German Sub",
    "sub-de": "German Sub",
    "english-sub": "English Sub",
    "eng-sub": "English Sub",
    "en-sub": "English Sub",
    "sub-en": "English Sub",
    "english-dub": "English Dub",
    "eng-dub": "English Dub",
    "en-dub": "English Dub",
    "dub-en": "English Dub",
}

# One upload, one of its seasons or one of its files
_ARCHIVE = r"^https?://(?:www\.)?archive\.org/details/(?P<id>[A-Za-z0-9][\w.-]*)"
ARCHIVE_SERIES_PATTERN = re.compile(rf"{_ARCHIVE}/?$", re.ASCII)
ARCHIVE_SEASON_PATTERN = re.compile(
    rf"{_ARCHIVE}\?staffel=(?P<season>\d{{1,4}})$", re.ASCII
)
ARCHIVE_EPISODE_PATTERN = re.compile(rf"{_ARCHIVE}/(?P<file>[^\s?#]+)$", re.ASCII)
ARCHIVE_PATTERN = re.compile(
    rf"{_ARCHIVE}(?:/?|\?staffel=(?P<season>\d{{1,4}})|/(?P<file>[^\s?#]+))$", re.ASCII
)

# The programme is named behind the "#", in front of it is only the website
_MEDIATHEK = r"^https?://(?:www\.)?mediathekviewweb\.de/?#query=[^\s&]*&"
MEDIATHEK_SERIES_PATTERN = re.compile(rf"{_MEDIATHEK}sendung=[^\s&]+$")
MEDIATHEK_SEASON_PATTERN = re.compile(
    rf"{_MEDIATHEK}sendung=[^\s&]+&staffel=\d{{1,4}}$"
)
MEDIATHEK_EPISODE_PATTERN = re.compile(
    rf"{_MEDIATHEK}(?:sendung=[^\s&]+&staffel=\d{{1,4}}&folge=\d{{1,4}}"
    r"|titel=[^\s&]+&thema=[^\s&]+(?:&datum=\d{4}-\d\d-\d\d)?)$"
)
MEDIATHEK_PATTERN = re.compile(
    "|".join(
        pattern.pattern
        for pattern in (
            MEDIATHEK_SERIES_PATTERN,
            MEDIATHEK_SEASON_PATTERN,
            MEDIATHEK_EPISODE_PATTERN,
        )
    )
)
