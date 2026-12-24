import os
from pathlib import Path


def resolve_download_path(selected_path: str | Path | None = None) -> Path:
    """Expand model paths beneath home; CLI output paths arrive absolute."""
    value = selected_path
    if not value or (isinstance(value, str) and not value.strip()):
        value = os.getenv("ANIWORLD_DOWNLOAD_PATH", "").strip() or "Downloads"
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path.home() / path


def temp_dir() -> Path | None:
    """The staging folder for partial downloads, None to keep them beside the file.

    With ANIWORLD_TEMP_DIR set, every partial file of a download is written
    there and only the finished episode is moved into the download path, so a
    versioned or synced target never sees the temporary files.
    """
    value = os.getenv("ANIWORLD_TEMP_DIR", "").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path.home() / path


def staging_path(episode_path: str | Path, suffix: str) -> Path:
    """Where a partial file of ``episode_path`` with ``suffix`` is written.

    Without a temp folder this is the old place beside the episode. With one,
    each episode gets its own subfolder (named after a hash of its target
    path) so two episodes with the same file name in different series never
    share partial files.
    """
    episode_path = Path(episode_path)
    root = temp_dir()
    if root is None:
        return episode_path.with_suffix(suffix)
    import hashlib

    key = hashlib.sha1(
        str(episode_path.absolute()).encode("utf-8"), usedforsecurity=False
    ).hexdigest()[:16]
    folder = root / key
    folder.mkdir(parents=True, exist_ok=True)
    return folder / episode_path.with_suffix(suffix).name


def remove_staging_folder(episode_path: str | Path) -> None:
    """Drop the episode's staging subfolder once it is empty."""
    root = temp_dir()
    if root is None:
        return
    import hashlib

    key = hashlib.sha1(
        str(Path(episode_path).absolute()).encode("utf-8"), usedforsecurity=False
    ).hexdigest()[:16]
    try:
        (root / key).rmdir()
    except OSError:
        pass


def move_into_place(source: str | Path, target: str | Path) -> None:
    """Move a finished file onto its target, also across file systems."""
    try:
        os.replace(source, target)
        return
    except OSError as exc:
        import errno

        if exc.errno != errno.EXDEV:
            raise
    import shutil

    # Copy beside the target first: a crash mid-copy must never leave a cut
    # file under the final name, where it would count as finished.
    part = Path(target).with_name(Path(target).name + ".part")
    try:
        shutil.copyfile(source, part)
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    Path(source).unlink(missing_ok=True)


def stream_language(stream) -> str:
    """The language tag of an ffprobe stream, "" without one.

    Matroska files tagged by some tools carry it as ``LANGUAGE``.
    """
    tags = stream.get("tags") or {}
    return str(tags.get("language") or tags.get("LANGUAGE") or "").lower()
