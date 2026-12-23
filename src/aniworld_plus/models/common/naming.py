"""Template paths for movie and series models."""

import os
import re
from pathlib import Path

from ...config import NAMING_TEMPLATE
from .common import clean_title
from .numbering import (
    downloaded_episode_owners,
    episode_file_matches_source,
    season_episode_context,
    season_episode_numbers_enabled,
)
from .titles import (
    episode_number_padding,
    existing_season_folder,
    existing_series_folder,
    reuse_existing_folder_enabled,
    season_folder_padding,
    season_folder_style,
)


def unquote_template(template):
    if len(template) >= 2 and template[0] in "\"'" and template[-1] == template[0]:
        return template[1:-1]
    return template


def naming_template():
    return unquote_template(os.getenv("ANIWORLD_NAMING_TEMPLATE", NAMING_TEMPLATE))


def template_has_season(template):
    return bool(re.search(r"\{season\b|%season%", template))


def split_template_extension(template):
    stem, dot, extension = template.rpartition(".")
    if dot and "/" not in extension and stem.rpartition("/")[2]:
        return stem, extension.strip()
    return template, ""


def naming_extension():
    return split_template_extension(naming_template())[1] or "mkv"


def numbered_episode_path(episode, number, *, padding=None, legacy_folders=False):
    """Render the existing AniWorld/SerienStream template with one episode number."""
    if padding is None:
        padding = episode_number_padding()
    template = naming_template()
    values = {
        "title": episode.series.title_cleaned,
        "year": episode.series.release_year,
        "imdbid": episode.series.imdb,
        "season": f"{episode.season.season_number:02d}",
        "episode": f"{number:0{padding}d}",
        "language": episode.selected_language,
        "resolution": getattr(episode, "_resolution", "unknown"),
    }
    folders, _, filename = template.rpartition("/")
    for key in values:
        placeholder = f"%{key}%"
        replacement = f"{{{key}}}"
        filename = filename.replace(placeholder, replacement)
        if not legacy_folders:
            folders = folders.replace(placeholder, replacement)
    parts = folders.split("/") if "/" in template else []
    root = Path(episode.selected_path)
    # Opt-in: reuse a matching folder already on disk (e.g. one Sonarr made)
    # instead of creating a second, differently-decorated one next to it. Only
    # when the templated folder is not already there, so an existing library
    # keeps its own layout, and never for the legacy-folder lookup.
    reuse = reuse_existing_folder_enabled() and not legacy_folders
    base = root
    tied = None
    if parts:
        base = root / parts[0].format(**values)
        # A folder tied to this series by hand always wins, reuse or not: the
        # library said where this series lives.
        tied = None if legacy_folders else _tied_folder(root, episode)
        if tied is not None:
            base = tied
        elif reuse and not base.is_dir():
            match = existing_series_folder(root, values["title"])
            # Never a folder tied by hand to another series ("Naruto" holding
            # Shippuden): the name fits, the content does not.
            if match is not None and not _tied_elsewhere(match.name, episode):
                base = match
    folder = base
    if len(parts) > 1:
        folder = base / parts[1].format(
            **_season_folder_values(
                values, episode, base, follow=reuse or tied is not None
            )
        )
        if (reuse or tied is not None) and not folder.is_dir():
            match = existing_season_folder(base, episode.season.season_number)
            if match is not None:
                folder = match
    filename, _ = split_template_extension(filename)
    return base, folder / f"{filename.format(**values)}.{episode._file_extension}"


def _season_folder_values(values, episode, base, *, follow):
    """``values`` with the season spelled for the season folder.

    The file name keeps "S01"; only the folder changes. With ``follow`` (the
    series folder belongs to a library) the existing season folders decide,
    otherwise ``ANIWORLD_SEASON_FOLDER_PADDING``.
    """
    number = episode.season.season_number
    style = season_folder_style(base) if follow else None
    if style == "unpadded":
        digits = 1
    elif style == "padded":
        digits = 2
    else:
        digits = season_folder_padding()
    if digits == 2 or number == 0:
        return values
    return {**values, "season": f"{number:0{digits}d}"}


def _tied_folder(root, episode):
    """A folder under ``root`` the library tied to this series by hand, or None.

    For names no title match can find ("Kono Suba" for "KonoSuba: God's
    blessing..."). The matches live in the web app's database; a CLI run
    without it simply has none.
    """
    series_url = getattr(getattr(episode, "series", None), "url", None)
    if not series_url:
        return None
    try:
        from ...providers import normalize_url
        from ...web import db

        wanted = normalize_url(series_url)
        names = [
            name
            for name, row in db.all_folder_matches().items()
            if normalize_url(row["series_url"]) == wanted
        ]
    except Exception:
        return None
    found = [root / name for name in names if (root / name).is_dir()]
    return found[0] if len(found) == 1 else None


def _tied_elsewhere(folder_name, episode):
    """True when ``folder_name`` is tied by hand to a different series."""
    series_url = getattr(getattr(episode, "series", None), "url", None)
    try:
        from ...providers import normalize_url
        from ...web import db

        row = db.get_folder_match(folder_name)
        if not row:
            return False
        return not series_url or normalize_url(row["series_url"]) != normalize_url(
            series_url
        )
    except Exception:
        return False


def legacy_numbered_episode_paths(episode):
    """Yield the paths rendered before percent placeholders worked in folders."""
    template = naming_template()
    if "%" not in template.rpartition("/")[0]:
        return
    for number in dict.fromkeys(
        (episode.episode_number, episode.season_episode_number)
    ):
        for padding in (3, 2):
            legacy = numbered_episode_path(
                episode, number, padding=padding, legacy_folders=True
            )
            if legacy != numbered_episode_path(episode, number, padding=padding):
                yield legacy


def existing_numbered_episode_path(episode):
    """Keep using existing downloads at their seasonal or legacy template paths."""
    seasonal = episode.season_episode_number
    preferred = seasonal if season_episode_numbers_enabled() else episode.episode_number
    base, path = numbered_episode_path(episode, preferred)
    candidates = [
        (number, *numbered_episode_path(episode, number, padding=padding))
        for number in dict.fromkeys((episode.episode_number, seasonal))
        for padding in (3, 2)
    ]
    existing = [entry for entry in candidates if entry[2].is_file()]
    if existing:
        episodes = season_episode_context(episode)
        numbers = {
            number
            for entry in episodes
            for number in (entry.episode_number, entry.season_episode_number)
        }
        have = {}
        for number in numbers:
            files = {
                numbered_episode_path(episode, number, padding=padding)[1]
                for padding in (3, 2)
            }
            have[episode.season.season_number, number] = [
                file for file in files if file.is_file()
            ]
        owners = downloaded_episode_owners(episodes, have)
        for _, candidate_base, candidate in existing:
            if owners.get(candidate) == episode.url:
                return candidate_base, candidate
    # Literal folders could be shared across series, so numbering alone is unsafe.
    for candidate_base, candidate in legacy_numbered_episode_paths(episode):
        if candidate.is_file() and episode_file_matches_source(candidate, episode.url):
            return candidate_base, candidate
    if any(number == preferred for number, _, _ in existing):
        raise ValueError(
            f"Episode path belongs to a different episode or could not be verified: {path}"
        )
    return base, path


def template_path(root, template, values, *, is_series, movie_folder=True):
    """Format all path components, keeping metadata inside each component."""
    template = unquote_template(template)
    for key in values:
        template = template.replace(f"%{key}%", f"{{{key}}}")
    values = {key: clean_title(str(value or "")) for key, value in values.items()}
    if "title" in values and not values["title"]:
        # a page whose title was not found: never "(2024)/(2024).mkv" for all
        raise ValueError("No title found on the page; the file name would be empty")
    parts = template.split("/")
    if not is_series:
        parts = [part for part in parts[:-1] if "{season}" not in part] + parts[-1:]
        parts[-1] = parts[-1].replace("{title} S{season}E{episode}", "{title} ({year})")
        parts[-1] = parts[-1].replace("S{season}E{episode}", "")
        if not movie_folder:
            parts = parts[-1:]
    stem, extension = split_template_extension(parts[-1])
    if extension:
        parts[-1] = f"{stem}.{extension}"
    formatted = []
    last = len(parts) - 1
    for index, part in enumerate(parts):
        part = part.format(**values)
        part = re.sub(r"\s*\[imdbid-\]\s*", " ", part)
        part = part.replace("()", "")
        part = clean_title(part)
        part = re.sub(r"\s+", " ", part).strip(" .")
        # an empty field before the extension ("Title ().mkv") left "Title .mkv"
        if extension and index == last:
            part = re.sub(r" +\.([A-Za-z0-9]{1,5})$", r".\1", part)
        if part in {"", ".", ".."}:
            continue
        formatted.append(part)
    if not formatted:
        raise ValueError("Naming template does not produce a filename")
    path = Path(root).expanduser().joinpath(*formatted)
    return path if extension else Path(f"{path}.mkv")
