"""Match a series title against folders already on disk.

The naming template appends decoration to a series folder, so "Naruto (2002)
[imdbid-tt0409591]" on disk still belongs to "Naruto". These helpers recognise
that, both for the library's "already downloaded" detection and for writing new
episodes into a folder that is already there under a different-looking name
(for example one an external tool such as Sonarr created).

The matcher lived in ``web/media.py``; it moved here so the download models can
share the one implementation instead of the web layer owning logic the models
need too.
"""

import os
import re
import unicodedata

# clean_title strips these from a folder name, so a title still carrying them
# would never match its own folder. A test keeps the two lists in step.
FOLDER_UNSAFE = re.compile(r'[<>:"/\\|?*]')

# The same title reads back with straight or curly quotes depending on where
# it came from, "Ao-chan Can't Study!" against "Ao-chan Can’t Study!".
_SMART_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})

# "Ice Age 2 – Jetzt taut's" on a site, "Ice Age 2 - Jetzt taut's" on disk.
_DASHES = str.maketrans({"–": "-", "—": "-"})

# What the naming template appends is bracketed: "(2019)", "[imdbid-tt0409591]"
_DECORATION_OPENERS = "([{"

# A custom template may separate instead, "Naruto - 2002". That is only an
# extra when a number follows it, or "Ao-chan Can't Study! - The Movie" would
# be claimed by "Ao-chan Can't Study!".
_DECORATION_SEPARATORS = "-–—_~."

# A season folder: "Season 1", "Season 01", "Staffel 1", "S1", with any amount
# of leading zeroes. The trailing number is what identifies the season.
_SEASON_FOLDER_RE = re.compile(r"^(?:season|staffel|s)\s*0*(\d+)$", re.IGNORECASE)

# Where season 0 lives when another tool created the series: Sonarr and
# Jellyfin call it "Specials".
_SPECIALS_FOLDERS = {"specials", "special"}

# Trailing bracketed decoration, "(2023)" or "[imdbid-tt...]".
_TRAILING_DECORATION = re.compile(r"\s*[([{].*$")


def normalise_title(value):
    text = str(value).translate(_SMART_QUOTES).translate(_DASHES)
    text = FOLDER_UNSAFE.sub("", text)
    # collapse whitespace, dropping a character can leave a double space
    return " ".join(text.lower().split())


def _is_decoration(rest):
    """Whether what trails the title is the template's doing, not more title."""
    if not rest:
        return True
    if rest[0] in _DECORATION_OPENERS:
        return True
    if rest[0] in _DECORATION_SEPARATORS:
        tail = rest[1:].lstrip()
        return bool(tail) and (tail[0].isdigit() or tail[0] in _DECORATION_OPENERS)
    return False


def folder_matches_title(folder_name, title):
    """Whether a folder on disk holds this title.

    The folder carries whatever the naming template added, so "Naruto (2002)
    [imdbid-tt0409591]" belongs to "Naruto". Anything else trailing it is a
    different series, and punctuation counts: "K-On!!" is not "K-On!" any
    more than "Naruto Shippuden" is "Naruto".
    """
    name = normalise_title(folder_name)
    title = normalise_title(title)
    if not title or not name.startswith(title):
        return False
    return _is_decoration(name[len(title) :].lstrip())


def _loose_key(value):
    """Letters and digits only: "Frieren - Beyond..." equals "Frieren: Beyond...".

    Other tools rewrite what a filesystem dislikes (Sonarr turns ":" into " -",
    "?" into "_" or nothing), so a folder they made only matches its title once
    punctuation is out of the comparison.
    """
    text = _TRAILING_DECORATION.sub("", str(value)) or str(value)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", text.lower().replace("&", "and"))


def loose_matches(folders, title):
    """The folder another tool named, punctuation rewritten, as a list.

    Only an exact match on letters and digits, and only a single one: the
    wrong series is worse than none.
    """
    key = _loose_key(title)
    loose = [entry for entry in folders if key and _loose_key(entry.name) == key]
    return loose if len(loose) == 1 else []


def _no_known_folders(title):
    return ()


# The web layer knows folders by what they were matched to ("Kono Suba"); it
# puts its lookup here. Called with a title, returns folder names.
known_folders = _no_known_folders


def _subdirs(base):
    if not base.is_dir():
        return []
    try:
        return [entry for entry in base.iterdir() if entry.is_dir()]
    except OSError:
        return []


def existing_series_folder(base_dir, title, *, known=True):
    """A folder under ``base_dir`` that already holds ``title``, or None.

    Returns a match only when it is unambiguous: exactly one folder matches, or
    one matches with no decoration at all (the plain title) among several. When
    two decorated folders could both be the series the caller is left to create
    the templated folder rather than risk writing into the wrong one.

    ``known=False`` leaves out the folders only the completeness check matched.
    """
    folders = _subdirs(base_dir)
    matches = [entry for entry in folders if folder_matches_title(entry.name, title)]
    if not matches:
        names = set(known_folders(title)) if known else ()
        known = [entry for entry in folders if entry.name in names]
        found = known if len(known) == 1 else loose_matches(folders, title)
        return found[0] if found else None
    if len(matches) == 1:
        return matches[0]
    wanted = normalise_title(title)
    plain = [entry for entry in matches if normalise_title(entry.name) == wanted]
    if len(plain) == 1:
        return plain[0]
    return None


def is_season_folder(name):
    """Whether a folder of this name holds one season of a series."""
    name = name.strip()
    return bool(_SEASON_FOLDER_RE.match(name)) or name.lower() in _SPECIALS_FOLDERS


def existing_season_folder(series_dir, season_number):
    """A folder under ``series_dir`` for ``season_number``, or None.

    Matches "Season 1", "Season 01", "Staffel 1" and the like so a new episode
    joins the season folder already on disk instead of a second one that only
    differs in zero padding. Season 0 also matches a "Specials" folder.
    """
    try:
        wanted = int(season_number)
    except (TypeError, ValueError):
        return None
    candidates = []
    for entry in _subdirs(series_dir):
        match = _SEASON_FOLDER_RE.match(entry.name.strip())
        if (
            match
            and int(match.group(1)) == wanted
            or wanted == 0
            and entry.name.strip().lower() in _SPECIALS_FOLDERS
        ):
            candidates.append(entry)
    if not candidates:
        return None
    # Prefer the template's own spelling ("Season 01") when it is one of them,
    # so turning the option on mid-library does not scatter episodes.
    padded = f"season {wanted:02d}"
    for entry in candidates:
        if normalise_title(entry.name) == padded:
            return entry
    return candidates[0]


_UNPADDED_SEASON_RE = re.compile(r"^(?:season|staffel)\s+[1-9]\d*$", re.IGNORECASE)
_PADDED_SEASON_RE = re.compile(r"^(?:season|staffel)\s+0\d+$", re.IGNORECASE)


def season_folder_style(series_dir):
    """How the season folders under ``series_dir`` are spelled.

    ``"unpadded"`` for "Season 1" (Sonarr's default), ``"padded"`` for
    "Season 01", None when there is no numbered season folder yet. A new
    season folder follows its siblings so one series does not end up with
    "Season 1" next to "Season 02". Season 0 does not count either way.
    """
    unpadded = padded = 0
    for entry in _subdirs(series_dir):
        name = entry.name.strip()
        if _UNPADDED_SEASON_RE.match(name):
            unpadded += 1
        elif _PADDED_SEASON_RE.match(name) and not re.search(r"\s0+$", name):
            padded += 1
    if unpadded > padded:
        return "unpadded"
    if padded:
        return "padded"
    return None


def _env_int(name, default, low, high):
    try:
        value = int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default
    return min(max(value, low), high)


def episode_number_padding():
    """Digits of the episode number in new file names (S01E05 vs S01E005)."""
    return _env_int("ANIWORLD_EPISODE_PADDING", 3, 2, 3)


def season_folder_padding():
    """Digits of the season number in a new season folder name."""
    return _env_int("ANIWORLD_SEASON_FOLDER_PADDING", 2, 1, 2)


def reuse_existing_folder_enabled():
    """Opt-in: write into a matching library folder instead of a new one."""
    return os.getenv("ANIWORLD_REUSE_EXISTING_FOLDER", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
