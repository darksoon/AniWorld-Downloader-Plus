"""Library browsing.

Everything is loaded on demand: listing the locations only checks that the
directories exist, opening a location lists its folder names, and only opening
a single title walks that one folder. Nothing ever scans the whole tree.
"""

import hashlib
import os
import re
import shutil
import threading
import time

from ..logger import get_logger
from . import db, paths
from .media import EPISODE_RE, is_partial_download

logger = get_logger(__name__)

VIDEO_EXTENSIONS = {
    ".mkv",
    ".mp4",
    ".avi",
    ".webm",
    ".flv",
    ".mov",
    ".wmv",
    ".m4v",
    ".ts",
}


class LibraryError(ValueError):
    """Raised for an invalid library request."""


def _resolve_base(custom_path_id, lang_folder):
    """Turn the request parameters into a directory, rejecting anything unknown."""
    if custom_path_id:
        base = paths.custom_path_base(custom_path_id)
        if base is None:
            raise LibraryError("Custom path not found")
    else:
        base = paths.default_download_path()

    if lang_folder:
        if lang_folder not in paths.ALL_LANG_FOLDERS:
            raise LibraryError("Invalid language folder")
        base = base / lang_folder
    return base


def list_locations():
    """Browsable roots, one entry per (download path x language folder)."""
    separated = paths.lang_separation_enabled()
    locations = []

    for label, path_id, root in paths.download_roots():
        if not separated:
            locations.append(
                {
                    "label": label,
                    # how the completeness report names this location
                    "where": label,
                    "custom_path_id": path_id,
                    "lang_folder": None,
                    "path": str(root),
                    "exists": root.is_dir(),
                }
            )
            continue

        for folder in paths.ALL_LANG_FOLDERS:
            base = root / folder
            if not base.is_dir():
                continue
            locations.append(
                {
                    "label": label,
                    "where": f"{label} / {folder}",
                    "custom_path_id": path_id,
                    "lang_folder": folder,
                    "path": str(base),
                    "exists": True,
                }
            )

    return {"lang_separation": separated, "locations": locations}


def list_titles(custom_path_id=None, lang_folder=None):
    """Folder names inside one location. A single iterdir, no recursion."""
    base = _resolve_base(custom_path_id, lang_folder)
    if not base.is_dir():
        return []

    skip = set(paths.ALL_LANG_FOLDERS) if not lang_folder else set()
    try:
        entries = list(base.iterdir())
    except OSError as exc:
        logger.warning("Could not read %s: %s", base, exc)
        return []

    titles = [
        entry.name
        for entry in entries
        if entry.is_dir() and entry.name not in skip and not entry.name.startswith(".")
    ]
    titles.sort(key=str.lower)
    return titles


def _movie_files(target):
    """Video files with no SxxExx pattern, e.g. a standalone film. Stable order.

    Temporary download and remux outputs are hidden until they are moved
    to their final filenames.
    """
    files = [
        f
        for f in target.rglob("*")
        if f.is_file()
        and not is_partial_download(f)
        and f.suffix.lower() in VIDEO_EXTENSIONS
        and not EPISODE_RE.search(f.name)
    ]
    files.sort(key=lambda f: f.name.lower())
    return files


def _movie_id(target, file, stat):
    """Keep the selection stable across reordering but reject a replacement file."""
    identity = (
        f"{file.relative_to(target)}\0{stat.st_dev}:{stat.st_ino}:"
        f"{stat.st_ctime_ns}:{stat.st_mtime_ns}:{stat.st_size}"
    )
    return hashlib.sha256(os.fsencode(identity)).hexdigest()


def classify_title(target):
    """Whether a title folder has numbered seasons, movie files, or both.

    A folder-scoped walk (only this title, never the whole tree), used to
    sort a title into the "series" and/or "movies" groups in the library
    view. In-progress (.temp_) files count too: they already carry the
    SxxExx marker, or lack of it, in their filename, so classification does
    not have to wait for the download to finish.
    """
    has_series = False
    has_movies = False
    for file in target.rglob("*"):
        if not file.is_file():
            continue
        if EPISODE_RE.search(file.name):
            has_series = True
        elif file.suffix.lower() in VIDEO_EXTENSIONS:
            has_movies = True
    return has_series, has_movies


# Walking every title folder on each page load is slow on big or
# network libraries. A title is only walked again once its folder or one of its
# direct subfolders (the seasons) changed.
_classify_cache = {}
_classify_lock = threading.Lock()


def _signature(target):
    try:
        stat = target.stat()
        parts = [stat.st_mtime_ns]
        with os.scandir(target) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    parts.append(
                        (entry.name, entry.stat(follow_symlinks=False).st_mtime_ns)
                    )
        return tuple(sorted(parts[1:])) + (parts[0],)
    except OSError:
        return None


_CLASSIFY_MAX_AGE = 600  # deeper changes (below the season folders) show up after this


def _classify_cached(target):
    sig = _signature(target)
    if sig is not None:
        sig = sig + (int(time.time() // _CLASSIFY_MAX_AGE),)
    key = str(target)
    with _classify_lock:
        hit = _classify_cache.get(key)
    if sig is not None and hit and hit[0] == sig:
        return hit[1]
    result = classify_title(target)
    if sig is not None:
        with _classify_lock:
            if len(_classify_cache) > 20000:
                _classify_cache.clear()
            _classify_cache[key] = (sig, result)
    return result


def read_title(folder, custom_path_id=None, lang_folder=None):
    """Seasons and episode files of one title. Only this folder is walked.

    Files without a SxxExx marker are not skipped outright: if they are a
    video file they are almost always a movie rather than a missing episode,
    so they are grouped under a synthetic "movie" season instead of vanishing
    from the listing.
    """
    base = _resolve_base(custom_path_id, lang_folder)
    target = _safe_child(base, folder)
    if target is None or not target.is_dir():
        raise LibraryError("Title not found")

    seasons = {}
    total_size = 0
    total_episodes = 0

    for file in target.rglob("*"):
        if not file.is_file() or is_partial_download(file):
            continue
        match = EPISODE_RE.search(file.name)
        if not match:
            continue

        season = str(int(match.group(1)))
        episode = int(match.group(2))
        try:
            size = file.stat().st_size
        except OSError:
            size = 0
        is_video = file.suffix.lower() in VIDEO_EXTENSIONS

        rel_path = file.relative_to(target).as_posix()
        entries = seasons.setdefault(season, [])
        if any(e["path"] == rel_path for e in entries):
            continue
        entries.append(
            {
                "episode": episode,
                "file": file.name,
                "path": rel_path,
                "size": size,
                "is_video": is_video,
            }
        )
        total_size += size
        if is_video:
            total_episodes += 1

    for entries in seasons.values():
        entries.sort(key=lambda e: e["episode"])

    movies = []
    for file in _movie_files(target):
        try:
            stat = file.stat()
        except OSError:
            continue
        movies.append(
            {
                "episode": len(movies) + 1,
                "file": file.name,
                "movie_path": file.relative_to(target).as_posix(),
                "movie_id": _movie_id(target, file, stat),
                "size": stat.st_size,
                "is_video": True,
            }
        )
        total_size += stat.st_size
        total_episodes += 1
    if movies:
        seasons["movie"] = movies

    return {
        "folder": folder,
        "seasons": seasons,
        "total_episodes": total_episodes,
        "total_size": total_size,
    }


def _safe_child(base, folder):
    """Return a child within `base`, excluding the base itself."""
    name = str(folder or "")
    if not name or "/" in name or "\\" in name or "\x00" in name or ".." in name:
        return None
    child = base / name
    try:
        resolved_base = base.resolve()
        resolved_child = child.resolve()
        if resolved_child == resolved_base:
            return None
        resolved_child.relative_to(resolved_base)
    except (ValueError, OSError):
        return None
    return child


def _is_language_folder(base, target):
    """Recognize a reserved language directory and any alias to it."""
    if target.name in paths.ALL_LANG_FOLDERS:
        return True
    for folder in paths.ALL_LANG_FOLDERS:
        try:
            if target.samefile(base / folder):
                return True
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise LibraryError("Could not verify the folder to delete") from exc
    return False


def delete(
    folder,
    season=None,
    episode=None,
    custom_path_id=None,
    lang_folder=None,
    movie_id=None,
    file_path=None,
):
    """Delete a whole title, one season, a single episode, or one movie file.

    A single episode is addressed by ``file_path`` (relative to the title
    folder) so that duplicates sharing the same SxxExx marker, e.g.
    ``S01E003 (1).mkv`` next to ``S01E003.mkv``, are never deleted together.
    """
    if movie_id is not None and season != "movie":
        raise LibraryError("movie_id requires the movie season")
    for number in (season, episode):
        if number is not None and season != "movie" and not _is_number(number):
            raise LibraryError("season and episode must be numbers")

    from . import completeness, upgrades

    # A repair or a swap renames the only good copy. Both take one of these
    # locks for it, so none can start between the look below and the delete.
    with completeness._delete_lock, upgrades._swap_lock:
        return _delete(
            folder,
            season,
            episode,
            custom_path_id,
            lang_folder,
            movie_id,
            file_path,
        )


def _is_number(value):
    return not isinstance(value, bool) and re.fullmatch(r"\d{1,6}", str(value))


def _delete(folder, season, episode, custom_path_id, lang_folder, movie_id, file_path):
    base = _resolve_base(custom_path_id, lang_folder)
    target = _safe_child(base, folder)
    if target is None or (not lang_folder and _is_language_folder(base, target)):
        raise LibraryError("Invalid folder name")
    if not target.is_dir():
        raise LibraryError("Nothing found to delete")

    if season is None:
        if any(_set_aside(f) for f in target.rglob("*") if f.is_file()):
            # a repair or a swap is running: that file is the only good copy
            raise LibraryError(
                "A file in this folder is being repaired or replaced; try again later"
            )
        try:
            shutil.rmtree(target)
        except OSError as exc:
            logger.warning("Could not delete %s: %s", target, exc)
            raise LibraryError("Could not delete the folder") from exc
        return 1

    if season == "movie":
        if episode is not None and not movie_id:
            raise LibraryError("Reload the library to get a movie_id for this movie.")
        deleted = 0
        for file in _movie_files(target):
            try:
                if (
                    movie_id is not None
                    and _movie_id(target, file, file.stat()) != movie_id
                ):
                    continue
                file.unlink()
                deleted += 1
                if movie_id is not None:
                    break
            except OSError:
                pass
        if deleted == 0:
            if movie_id is not None:
                raise LibraryError(
                    "Could not delete the selected movie. It may have changed."
                )
            raise LibraryError("Nothing found to delete")
        _prune_empty(target)
        return deleted

    if episode is not None:
        file = _episode_file(target, season, episode, file_path)
        try:
            file.unlink()
        except OSError as exc:
            logger.warning("Could not delete %s: %s", file, exc)
            raise LibraryError("Could not delete the file") from exc
        deleted = 1
        for sidecar in _sidecars(file):
            try:
                sidecar.unlink()
                deleted += 1
            except OSError:
                pass
        _prune_empty(target)
        return deleted

    deleted = 0
    for file in list(target.rglob("*")):
        match = EPISODE_RE.search(file.name)
        if (
            file.is_file()
            and match
            and not _set_aside(file)
            and int(match.group(1)) == int(season)
            and (episode is None or int(match.group(2)) == int(episode))
        ):
            try:
                file.unlink()
                deleted += 1
            except OSError:
                pass

    _prune_empty(target)
    if deleted == 0:
        raise LibraryError("Nothing found to delete")
    return deleted


def _episode_file(target, season, episode, file_path):
    """The one episode file to delete, validated to live inside ``target``."""

    def _matches(file):
        match = EPISODE_RE.search(file.name)
        return (
            match is not None
            and int(match.group(1)) == int(season)
            and int(match.group(2)) == int(episode)
        )

    if file_path is None:
        # Older clients without a file path: only an unambiguous match is
        # deleted, never every file that carries the same marker.
        candidates = [
            f
            for f in target.rglob("*")
            if f.is_file() and _matches(f) and not _set_aside(f)
        ]
        videos = [f for f in candidates if f.suffix.lower() in VIDEO_EXTENSIONS]
        if len(videos) == 1:
            return videos[0]
        if not candidates:
            raise LibraryError("Nothing found to delete")
        if len(candidates) > 1:
            raise LibraryError(
                "Several files match this episode. Reload the library and "
                "delete the file you mean."
            )
        return candidates[0]

    rel = str(file_path)
    parts = rel.replace("\\", "/").split("/")
    if (
        not rel
        or "\x00" in rel
        or rel.startswith("/")
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise LibraryError("Invalid file path")
    file = target.joinpath(*parts)
    try:
        file.resolve().relative_to(target.resolve())
    except (ValueError, OSError) as exc:
        raise LibraryError("Invalid file path") from exc
    if file.is_symlink() or not file.is_file():
        raise LibraryError("Nothing found to delete. Reload the library.")
    if _set_aside(file):
        raise LibraryError("This file is being repaired or replaced; try again later")
    if not _matches(file):
        raise LibraryError("The file does not belong to this episode.")
    return file


def _sidecars(video):
    """Subtitle and other non-video files named after a deleted video file."""
    if video.suffix.lower() not in VIDEO_EXTENSIONS:
        return []
    prefix = video.stem + "."
    try:
        siblings = list(video.parent.iterdir())
    except OSError:
        return []
    return [
        f
        for f in siblings
        if f.name.startswith(prefix)
        and f.suffix.lower() not in VIDEO_EXTENSIONS
        and not _set_aside(f)
        and not f.is_symlink()
        and f.is_file()
    ]


def _set_aside(file):
    """A file moved aside for a repair or an upgrade: the only good copy while
    its replacement downloads, so deleting a title never takes it along."""
    return file.name.endswith((".defekt", ".upgrade"))


def _prune_empty(root):
    """Remove directories left empty after a delete, deepest first."""
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass
    try:
        root.rmdir()
    except OSError:
        pass


def list_titles_with_meta(custom_path_id=None, lang_folder=None):
    """Titles plus which of "series"/"movies" each one belongs to.

    A title can be both (e.g. a series with a bonus film in the same
    folder), so this is a list of categories per title, not a single value.
    """
    base = _resolve_base(custom_path_id, lang_folder)
    titles = list_titles(custom_path_id, lang_folder)

    result = []
    for folder in titles:
        target = _safe_child(base, folder)
        has_series, has_movies = _classify_cached(target) if target else (True, False)
        categories = [
            c for c, flag in (("series", has_series), ("movies", has_movies)) if flag
        ]
        if not categories:
            categories = ["series"]
        result.append({"folder": folder, "categories": categories})
    return result


def custom_path_labels():
    return {entry["id"]: entry["name"] for entry in db.get_custom_paths()}
