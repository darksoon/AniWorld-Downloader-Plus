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
from pathlib import Path

# clean_title strips these from a folder name, so a title still carrying them
# would never match its own folder. A test keeps the two lists in step.
FOLDER_UNSAFE = re.compile(r'[<>:"/\\|?*]')

# The same title reads back with straight or curly quotes depending on where
# it came from, "Ao-chan Can't Study!" against "Ao-chan Can’t Study!".
_SMART_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})

# What the naming template appends is bracketed: "(2019)", "[imdbid-tt0409591]"
_DECORATION_OPENERS = "([{"

# A custom template may separate instead, "Naruto - 2002". That is only an
# extra when a number follows it, or "Ao-chan Can't Study! - The Movie" would
# be claimed by "Ao-chan Can't Study!".
_DECORATION_SEPARATORS = "-–—_~."

# A season folder: "Season 1", "Season 01", "Staffel 1", "S1", with any amount
# of leading zeroes. The trailing number is what identifies the season.
_SEASON_FOLDER_RE = re.compile(r"^(?:season|staffel|s)\s*0*(\d+)$", re.IGNORECASE)


def normalise_title(value):
    text = str(value).translate(_SMART_QUOTES)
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


def _subdirs(base):
    if not base.is_dir():
        return []
    try:
        return [entry for entry in base.iterdir() if entry.is_dir()]
    except OSError:
        return []


def existing_series_folder(base_dir, title):
    """A folder under ``base_dir`` that already holds ``title``, or None.

    Returns a match only when it is unambiguous: exactly one folder matches, or
    one matches with no decoration at all (the plain title) among several. When
    two decorated folders could both be the series the caller is left to create
    the templated folder rather than risk writing into the wrong one.
    """
    matches = [entry for entry in _subdirs(base_dir) if folder_matches_title(entry.name, title)]
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]
    wanted = normalise_title(title)
    plain = [entry for entry in matches if normalise_title(entry.name) == wanted]
    if len(plain) == 1:
        return plain[0]
    return None


def existing_season_folder(series_dir, season_number):
    """A folder under ``series_dir`` for ``season_number``, or None.

    Matches "Season 1", "Season 01", "Staffel 1" and the like so a new episode
    joins the season folder already on disk instead of a second one that only
    differs in zero padding.
    """
    try:
        wanted = int(season_number)
    except (TypeError, ValueError):
        return None
    candidates = []
    for entry in _subdirs(series_dir):
        match = _SEASON_FOLDER_RE.match(entry.name.strip())
        if match and int(match.group(1)) == wanted:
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


def reuse_existing_folder_enabled():
    """Opt-in: write into a matching library folder instead of a new one."""
    return os.getenv("ANIWORLD_REUSE_EXISTING_FOLDER", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
