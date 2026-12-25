"""Audio tracks that do not say which language they are in.

Players pick the track by its language tag, and so does this app when it looks
for an episode's languages. Files from elsewhere often lack it. This module
finds them, works out the language and writes it into the file.

The language comes from, in this order: the download history, the speech itself
(``speech.py``, optional), the file name. Where none of them is certain nothing
is suggested and the user chooses.

Nothing is written without a button press. Only the tag changes, never picture
or sound, every change is recorded and can be taken back. AVI has no room for a
language, so such a file is packed as MKV on the way, stream by stream.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from ..logger import get_logger
from . import db, paths

logger = get_logger(__name__)

LANGUAGES = ("deu", "jpn", "eng", "fra", "spa", "ita", "kor", "zho")
# Matroska and MP4 keep the older codes, players know both
_FILE_CODES = {"deu": "ger", "fra": "fre", "zho": "chi"}
_NONE = ("", "und", "unk")
_REPACKED = ".avi"  # becomes an MKV when a language is written
_EDITABLE = (".mkv", ".mp4", ".m4v", _REPACKED)
PROBE_TIMEOUT = 60
READERS = 4  # files read at the same time
WRITE_TIMEOUT = 1800
LOAD_TIMEOUT = 600  # the first start fetches the speech model
HEAR_TIMEOUT = 330
_LEFTOVER = ".temp_lang"  # name of a copy in the making
SETTLED = 120  # seconds since the last write before a file is touched

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_audio_tags (
    path TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    seconds REAL NOT NULL DEFAULT 0,
    tracks TEXT NOT NULL,
    guesses TEXT NOT NULL DEFAULT '{}',
    heard INTEGER NOT NULL DEFAULT 0,
    written TEXT NOT NULL DEFAULT '{}',
    written_at TEXT,
    error TEXT
)
"""

_lock = threading.Lock()
_stop = threading.Event()
_child = None  # the speech process while it runs
_state = {"phase": "", "done": 0, "total": 0, "last_run": None, "note": ""}


class TagError(Exception):
    """Why a file was left alone; one of the fixed texts in ERRORS."""


ERRORS = (
    "The file has changed since the check",
    "The file is still being written",
    "The file is shared with another program (hard link)",
    "This file type cannot hold a language",
    "The file could not be changed",
    "Copying would lose something of the picture or sound",
)


def _now():
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _session():
    return db.session()


def speech_available():
    return importlib.util.find_spec("faster_whisper") is not None


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def _probe(path):
    """(languages of the audio tracks, seconds), None when it cannot be read."""
    from ..models.common.common import _ISO639_B_TO_T
    from ..models.common.paths import stream_language

    try:
        done = subprocess.run(
            [
                *("ffprobe", "-v", "error", "-select_streams", "a", "-show_entries"),
                "format=duration:stream=index:stream_tags=language,LANGUAGE",
                *("-of", "json", str(path)),
            ],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT,
            check=False,
        )
        data = json.loads(done.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if done.returncode != 0:
        return None
    languages = []
    for stream in data.get("streams") or []:
        code = stream_language(stream)
        languages.append("" if code in _NONE else _ISO639_B_TO_T.get(code, code))
    try:
        seconds = float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    return languages, seconds


def _hidden_language(path):
    """The newer language field of Matroska, which FFmpeg does not show."""
    if path.suffix.lower() != ".mkv" or not shutil.which("mkvmerge"):
        return {}
    try:
        done = _call(["mkvmerge", "-J", str(path)], PROBE_TIMEOUT)
        found = json.loads(done.stdout or "{}").get("tracks") or []
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    codes = [
        str((track.get("properties") or {}).get("language_ietf") or "")
        for track in found
        if track.get("type") == "audio"
    ]
    return {i: code for i, code in enumerate(codes) if code.lower() not in _NONE}


def _call(command, limit):
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=limit,
        check=False,
        # mkvtoolnix aborts when the system names a locale it lacks
        env={**os.environ, "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"},
    )


def _drop_leftover(path):
    """Remove a copy that a restart cut short; the original is untouched."""
    try:
        if time.time() - path.stat().st_mtime > 24 * 3600:
            path.unlink()
    except OSError:
        pass


def _library_files():
    """{file: title folder} of every video; the innermost library counts."""
    from .library import VIDEO_EXTENSIONS

    found = {}
    bases = sorted({Path(b) for b in paths.scan_bases()}, key=lambda b: len(b.parts))
    for base in bases:
        for folder, folders, names in os.walk(base):
            folders[:] = [name for name in folders if not name.startswith(".")]
            for name in names:
                if name.startswith(f"{_LEFTOVER}-"):
                    _drop_leftover(Path(folder, name))
                if name.startswith(".") or ".temp_" in name:
                    continue
                path = Path(folder, name)
                if path.suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                try:
                    str(path).encode()
                except UnicodeEncodeError:  # no database could name this file
                    logger.warning("audio tags: skipping %r", str(path))
                    continue
                parts = path.relative_to(base).parts
                found[path] = base / parts[0]
    return found


# After the year or the episode number: before it, "German" is part of the title
_GERMAN_RE = re.compile(
    r"(?i)(?:(?<!\d)(?:19|20)\d\d(?!\d)|s\d{1,3}\s*e\d{1,4}).*"
    r"(?<![a-z])(?:german|gerdub|deutsch)(?![a-z])"
)
_NOT_PLAIN_RE = re.compile(
    r"(?i)(?<![a-z])(?:dl|ml|dual|multi|sub|subs|subbed|gersub|untertitel|omu|ut"
    r"|ov|vostfr)(?![a-z])"
)
_HISTORY = {
    "German Dub": "deu",
    "English Dub": "eng",
    "German Sub": "jpn",
    "English Sub": "jpn",
}


def _from_name(path):
    """A single track in a release named "German", without further languages."""
    name = path.name
    if _GERMAN_RE.search(name) and not _NOT_PLAIN_RE.search(name):
        return "deu"
    return None


def _from_history():
    from . import history

    try:
        with _session() as conn:
            conn.execute(history._TABLE)
            rows = conn.execute(
                "SELECT path, language FROM homelab_download_history"
                " WHERE path IS NOT NULL AND status = 'ok' ORDER BY id"
            ).fetchall()
    except Exception:  # the history only helps
        logger.exception("audio tags: the history could not be read")
        return {}
    return {
        row["path"]: _HISTORY[row["language"]]
        for row in rows
        if row["language"] in _HISTORY
    }


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------
def is_running():
    return _lock.locked()


def _start(target, *args):
    """Run one job at a time in the background; False when one is running."""
    if not _lock.acquire(blocking=False):
        return False
    _stop.clear()
    _state.update(phase="", done=0, total=0, note="")

    def run():
        try:
            target(*args)
        except Exception:
            logger.exception("audio tags: the job failed")
            _state["note"] = "failed"
        finally:
            _state["phase"] = ""
            _lock.release()

    threading.Thread(target=run, name="aniworld-audio-tags", daemon=True).start()
    return True


def start_check():
    return _start(_check)


def stop():
    _stop.set()
    child = _child
    if child is not None:  # it may be in the middle of a long answer
        child.kill()


def _read(path, title, old, history):
    """Take one file into the list unless it is the one already known there."""
    try:
        info = path.stat()
    except OSError:
        return
    if old and old[0] == info.st_size and abs(old[1] - info.st_mtime) < 1:
        return
    probe = _probe(path)
    if probe is None or not probe[0]:
        return
    languages, seconds = probe
    if "" in languages:
        for track, code in _hidden_language(path).items():
            if track < len(languages) and not languages[track]:
                languages[track] = code
    _remember(path, title, info, languages, seconds, history.get(str(path)))


def _gone(path):
    """True when the file was removed, not when its library is not mounted."""
    path = Path(path)
    return not path.exists() and any(
        path.is_relative_to(base) and _filled(base) for base in paths.scan_bases()
    )


def _forget(gone):
    with _session() as conn:
        conn.executemany(
            "DELETE FROM homelab_audio_tags WHERE path = ?", [(path,) for path in gone]
        )


def _check():
    files = _library_files()
    with _session() as conn:
        conn.execute(_SCHEMA)
        known = {
            row["path"]: (row["size"], row["mtime"])
            for row in conn.execute("SELECT path, size, mtime FROM homelab_audio_tags")
        }
    _state.update(phase="read", total=len(files))
    history = _from_history()

    def read(item):
        if _stop.is_set():
            return
        _state["done"] += 1
        _read(*item, known.get(str(item[0])), history)

    with ThreadPoolExecutor(READERS) as pool:
        list(pool.map(read, sorted(files.items())))
    if _stop.is_set():
        return
    _forget([path for path in known if Path(path) not in files and _gone(path)])
    if speech_available():
        _hear()
    if not _stop.is_set():
        _state["last_run"] = _now()


def _filled(base):
    try:
        return any(Path(base).iterdir())
    except OSError:
        return False


def _remember(path, title, info, languages, seconds, from_history):
    guesses = {}
    if languages == [""]:
        if from_history:
            guesses["0"] = [from_history, "history"]
        elif _from_name(path):
            guesses["0"] = [_from_name(path), "name"]
    with _session() as conn:
        old = conn.execute(
            "SELECT written, written_at FROM homelab_audio_tags WHERE path = ?",
            (str(path),),
        ).fetchone()
        written = _still_there(json.loads(old["written"]), languages) if old else {}
        conn.execute(
            "INSERT OR REPLACE INTO homelab_audio_tags (path, title, size, mtime,"
            " seconds, tracks, guesses, heard, written, written_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(path),
                str(title),
                info.st_size,
                info.st_mtime,
                seconds,
                json.dumps(languages),
                json.dumps(guesses),
                # what this app downloaded itself needs no second opinion
                int(bool(from_history) or "" not in languages),
                json.dumps(written),
                old["written_at"] if written else None,
            ),
        )


def _still_there(written, languages):
    """The recorded changes the file really carries."""
    return {
        track: code
        for track, code in written.items()
        if int(track) < len(languages) and languages[int(track)] == code
    }


def _hear(only=None):
    """Let the speech model listen to every track still without a language.

    ``only``: the paths to listen to, None for all.
    """
    global _child
    with _session() as conn:
        rows = conn.execute(
            "SELECT path, tracks, seconds FROM homelab_audio_tags WHERE heard = 0"
            " ORDER BY path"
        ).fetchall()
    if only is not None:
        rows = [row for row in rows if row["path"] in only]
    if not rows or _stop.is_set():
        return
    _state.update(phase="listen", done=0, total=len(rows))
    child = subprocess.Popen(
        # -P: this folder holds a requests.py that must not shadow the package
        [sys.executable, "-P", str(Path(__file__).with_name("speech.py"))],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    _child = child
    try:
        if _answer(child, LOAD_TIMEOUT) != "ready":
            if not _stop.is_set():
                logger.warning("audio tags: the speech model could not be loaded")
                _state["note"] = "speech"
            return
        for row in rows:
            heard, complete = {}, True
            for track, language in enumerate(json.loads(row["tracks"])):
                if language:
                    continue
                child.stdin.write(
                    json.dumps([row["path"], track, row["seconds"]]) + "\n"
                )
                child.stdin.flush()
                answer = _answer(child, HEAR_TIMEOUT)
                if _stop.is_set():
                    return
                if answer is None:
                    raise BrokenPipeError("no answer")
                complete &= answer[1]
                heard[str(track)] = answer[0]
            _store_heard(row["path"], heard, complete)
            _state["done"] += 1
    except OSError:
        if not _stop.is_set():
            logger.warning("audio tags: the speech model stopped")
            _state["note"] = "speech"
    finally:
        _child = None
        child.kill()
        child.wait()
        for pipe in (child.stdin, child.stdout):
            try:
                pipe.close()
            except OSError:
                pass


def _answer(child, limit):
    """The next line of the speech process, None when it died or took too long."""
    timer = threading.Timer(limit, child.kill)
    timer.start()
    try:
        return json.loads(child.stdout.readline() or "null")
    except ValueError:
        return None
    finally:
        timer.cancel()


def _store_heard(path, heard, complete=True):
    """Merge what was heard; an incomplete reading is repeated next time."""
    with _session() as conn:
        row = conn.execute(
            "SELECT guesses FROM homelab_audio_tags WHERE path = ?", (path,)
        ).fetchone()
        if row is None:
            return
        guesses = json.loads(row["guesses"])
        for track, language in heard.items():
            if language is None:
                continue
            if track in guesses and guesses[track][0] != language:
                guesses.pop(track)  # name and speech disagree: ask
            else:
                guesses[track] = [language, "speech"]
        conn.execute(
            "UPDATE homelab_audio_tags SET guesses = ?, heard = ? WHERE path = ?",
            (json.dumps(guesses), int(complete), path),
        )


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def _run(command):
    try:
        return _call(command, WRITE_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("audio tags: %s", exc)
        raise TagError(ERRORS[4]) from exc


def _write(path, languages, info):
    """Set ``{track: code}`` in the file ("" clears a tag) and prove it worked."""
    before = _probe(path)
    if before is None:
        raise TagError(ERRORS[4])
    target = _target(path)
    codes = {
        int(track): _FILE_CODES.get(code, code) or "und"
        for track, code in languages.items()
    }
    if path.suffix.lower() == ".mkv" and shutil.which("mkvpropedit"):
        command = ["mkvpropedit", str(path)]
        for track, code in codes.items():
            command += ["--edit", f"track:a{track + 1}", "--set", f"language={code}"]
        with _swap_lock():
            _same_file(path, info)
            done = _run(command)
        if done.returncode not in (0, 1):  # 1 is a warning
            logger.warning("audio tags: %s: %s", path, done.stdout[-300:])
            raise TagError(ERRORS[4])
    else:
        _rewrite(path, codes, info)
    after = _probe(target)
    wanted = list(before[0])
    for track, code in languages.items():
        wanted[int(track)] = code
    if after is None or after[0] != wanted:
        logger.warning("audio tags: %s: tags are %s, not %s", path, after, wanted)
        raise TagError(ERRORS[4])
    return after[0]


def _target(path):
    """Where the file is once a language was written into it."""
    return path.with_suffix(".mkv") if path.suffix.lower() == _REPACKED else path


def _swap_lock():
    from . import upgrades

    return upgrades._swap_lock


def _same_file(path, info):
    """Raise when another file took the path since ``info`` was read."""
    now = path.stat()
    if (now.st_ino, now.st_size, now.st_mtime_ns) != (
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
    ):
        raise TagError(ERRORS[0])


# What a copy may change by itself: positions, rates measured, muxer notes
_VOLATILE = re.compile(
    r"^(index|id|.*time.*|duration.*|start_.*|bit_rate|max_bit_rate|nb_.*|extradata.*"
    r"|avg_frame_rate|r_frame_rate|initial_padding|tags|disposition|codec_tag.*)$"
)


def _contents(path):
    """Every stream with its format and side data, plus chapters and length."""
    from ..models.common.paths import stream_language

    try:
        done = _call(
            [
                *("ffprobe", "-v", "error", "-show_streams", "-show_chapters"),
                *("-show_entries", "format=duration", "-of", "json", str(path)),
            ],
            PROBE_TIMEOUT,
        )
        data = json.loads(done.stdout or "{}")
        seconds = float((data.get("format") or {}).get("duration") or 0)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return None
    if done.returncode != 0:
        return None
    streams = []
    for stream in data.get("streams") or []:
        kept = {k: v for k, v in stream.items() if not _VOLATILE.match(k)}
        kept.pop("is_avc", None)  # how H.264 is wrapped, not what it holds
        kept.pop("nal_length_size", None)
        if kept.get("field_order") in ("progressive", "unknown"):
            del kept["field_order"]  # the usual case, not every muxer notes it
        kept["title"] = (stream.get("tags") or {}).get("title")
        kept["flags"] = sorted(k for k, v in stream["disposition"].items() if v)
        if stream.get("codec_type") != "audio":
            kept["language"] = stream_language(stream) or "und"
        streams.append(kept)
    return streams, len(data.get("chapters") or []), seconds


def _rewrite(path, codes, info):
    """Copy all streams into a new file with the tags, then take its place."""
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
    target = _target(path)
    if target != path:
        command += ["-fflags", "+genpts"]  # AVI does not note when to show a frame
    command += ["-i", str(path)]
    # Without "unofficial" the Dolby Vision settings are dropped silently
    command += ["-map", "0", "-c", "copy", "-strict", "unofficial"]
    for track, code in codes.items():
        command += [f"-metadata:s:a:{track}", f"language={code}"]
    if target == path:
        replace_by_copy(path, info, lambda fresh: [*command, str(fresh)])
        return
    data = _hashes(path)
    replace_by_copy(
        path,
        info,
        lambda fresh: [*command, str(fresh)],
        proof=lambda fresh: bool(data) and _hashes(fresh) == data,
        target=target,
        smallest=0.6,  # AVI spends many bytes on its index
    )
    _renamed(path, target)


def _hashes(path):
    """A checksum of the data of every stream, None when it cannot be read.

    H.264 is written differently in AVI and Matroska and has none.
    """
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0"]
    done = _run([*command, "-c", "copy", "-f", "streamhash", "-"])
    streams = _contents(path)
    if done.returncode != 0 or streams is None:
        return None
    lines = done.stdout.split()
    if len(lines) != len(streams[0]):
        return None
    return [
        "" if stream.get("codec_name") == "h264" else line
        for stream, line in zip(streams[0], lines, strict=True)
    ]


def _renamed(path, target):
    """Let the records follow a file that got another name."""
    from . import history

    with _session() as conn:
        conn.execute("DELETE FROM homelab_audio_tags WHERE path = ?", (str(target),))
        conn.execute(
            "UPDATE homelab_audio_tags SET path = ? WHERE path = ?",
            (str(target), str(path)),
        )
        # A file lying in the library itself is its own title
        conn.execute(
            "UPDATE homelab_audio_tags SET title = ? WHERE title = ?",
            (str(target), str(path)),
        )
        conn.execute(history._TABLE)
        conn.execute(
            "UPDATE homelab_download_history SET path = ? WHERE path = ?",
            (str(target), str(path)),
        )


def replace_by_copy(
    path, info, command, good=(0,), proof=None, drift=0, target=None, smallest=0.9
):
    """Let ``command(new file)`` copy the file and put the copy in its place.

    Only when every stream arrived and ``proof(new file)``, if given, agrees.
    ``drift``: seconds the length may change on purpose. ``target``: the name of
    the copy when it differs; nothing that lies there already is replaced.
    ``smallest``: the part of the old size the copy must have at least.
    """
    target = target or path
    if target != path and os.path.lexists(target):
        logger.warning("audio tags: %s exists already", target)
        raise TagError(ERRORS[4])
    if shutil.disk_usage(path.parent).free < info.st_size * 1.1:
        logger.warning("audio tags: no room to rewrite %s", path)
        raise TagError(ERRORS[4])
    fresh = path.with_name(f"{_LEFTOVER}-{uuid.uuid4().hex[:12]}{target.suffix}")
    try:
        done = _run(command(fresh))
        if done.returncode not in good:
            text = done.stderr or done.stdout
            logger.warning("audio tags: %s: %s", path, text[-300:])
            raise TagError(ERRORS[4])
        old, new = _contents(path), _contents(fresh)
        if (
            old is None
            or new is None
            or old[:2] != new[:2]
            or abs(old[2] - new[2]) > 2 + drift
            or fresh.stat().st_size < info.st_size * smallest
            or (proof is not None and not proof(fresh))
        ):
            logger.warning("audio tags: the copy of %s differs", path)
            raise TagError(ERRORS[5])
        shutil.copymode(path, fresh)
        if hasattr(os, "chown"):
            try:
                os.chown(fresh, info.st_uid, info.st_gid)
            except OSError:
                pass
        with open(fresh, "rb+") as handle:
            os.fsync(handle.fileno())
        with _swap_lock():
            _same_file(path, info)
            if target != path and os.path.lexists(target):
                raise TagError(ERRORS[4])
            os.replace(fresh, target)
            if target != path:
                path.unlink()
    finally:
        try:
            fresh.unlink(missing_ok=True)
        except OSError:
            logger.warning("audio tags: %s could not be removed", fresh)


def _downloading(path):
    """True while a download is putting another language into this file."""
    from ..models.common.paths import remove_staging_folder, staging_path

    folder = staging_path(path, ".x").parent
    try:
        return any(
            name.startswith((f"{path.stem}.temp_", f"{path.stem}.new."))
            for name in os.listdir(folder)
        )
    finally:
        remove_staging_folder(path)


def _guard(row):
    """The checked file and its state, provided nobody else uses it."""
    path = Path(row["path"])
    try:
        info = path.stat()
    except FileNotFoundError as exc:
        raise TagError(ERRORS[0]) from exc
    if info.st_size != row["size"] or abs(info.st_mtime - row["mtime"]) >= 1:
        raise TagError(ERRORS[0])
    if path.suffix.lower() not in _EDITABLE:
        raise TagError(ERRORS[3])
    if info.st_nlink > 1:  # a torrent client would find its copy damaged
        raise TagError(ERRORS[2])
    fresh = not row["written_at"] and time.time() - info.st_mtime < SETTLED
    if fresh or _downloading(path):
        raise TagError(ERRORS[1])
    return path, info


def _plan(row, language):
    """{track: code} to write into one file."""
    tracks = json.loads(row["tracks"])
    if language and len(tracks) == 1:
        return {"0": language} if not tracks[0] else {}
    return {
        track: code
        for track, (code, _how) in json.loads(row["guesses"]).items()
        if not tracks[int(track)]
    }


def _rows(titles):
    with _session() as conn:
        conn.execute(_SCHEMA)
        rows = conn.execute("SELECT * FROM homelab_audio_tags ORDER BY path").fetchall()
    return [dict(row) for row in rows if row["title"] in titles]


def apply(titles):
    """Write languages in the background: ``{title: language or None}``.

    None writes what was recognised and leaves the uncertain files alone.
    """
    return _start(_apply, dict(titles))


def undo(titles):
    """Take back what was written into these titles."""
    return _start(_undo, set(titles))


def _refresh(titles):
    """Look again at titles whose files are not the checked ones any more."""
    stale = {}
    for row in _rows(titles):
        try:
            info = Path(row["path"]).stat()
        except OSError:
            if _gone(row["path"]):
                stale.setdefault(row["title"], []).append(row["path"])
            continue
        if info.st_size != row["size"] or abs(info.st_mtime - row["mtime"]) >= 1:
            stale.setdefault(row["title"], [])
    if not stale:
        return
    _forget([path for gone in stale.values() for path in gone])
    known = {row["path"]: (row["size"], row["mtime"]) for row in _rows(set(stale))}
    history, read = _from_history(), set()
    for path, title in _library_files().items():
        if str(title) in stale:
            _read(path, title, known.get(str(path)), history)
            read.add(str(path))
    if speech_available():
        _hear(read)


def _apply(titles):
    _refresh(set(titles))
    work = [(row, _plan(row, titles[row["title"]])) for row in _rows(titles)]
    _change("write", [(row, plan) for row, plan in work if plan], False)


def _undo(titles):
    work = [(row, json.loads(row["written"])) for row in _rows(titles)]
    _change("undo", [(row, dict.fromkeys(w, "")) for row, w in work if w], True)


def _change(phase, work, undoing):
    _state.update(phase=phase, done=0, total=len(work))
    for row, languages in work:
        if _stop.is_set():
            return
        try:
            _change_one(row, languages, undoing)
        except TagError as exc:
            _save(row["path"], error=str(exc))
            logger.info("audio tags: %s: %s", row["path"], exc)
        except OSError as exc:
            _save(row["path"], error=ERRORS[4])
            logger.warning("audio tags: %s: %s", row["path"], exc)
        _state["done"] += 1


def _change_one(row, languages, undoing):
    path, info = _guard(row)
    written = json.loads(row["written"])
    if not undoing:
        # Noted first: whatever stops this halfway, the change can be taken back
        written = {**written, **languages}
        _save(row["path"], written=json.dumps(written), written_at=_now())
    try:
        tracks = _write(path, languages, info)
        path = _target(path)
    except (TagError, OSError):
        if not path.exists():
            path = _target(path)
        found = _probe(path)
        if found is not None:  # unknown: keep the note, the next check sorts it out
            _settle(path, found[0], written)
        raise
    _settle(path, tracks, written)


def _settle(path, tracks, written):
    """Record what the file says now."""
    info = path.stat()
    written = _still_there(written, tracks)
    _save(
        str(path),
        size=info.st_size,
        mtime=info.st_mtime,
        tracks=json.dumps(tracks),
        written=json.dumps(written),
        written_at=_now() if written else None,
        error=None,
    )


def _save(path, **values):
    fields = ", ".join(f"{name} = ?" for name in values)  # names from this file only
    with _session() as conn:
        conn.execute(
            f"UPDATE homelab_audio_tags SET {fields} WHERE path = ?",
            (*values.values(), path),
        )


# ---------------------------------------------------------------------------
# For the page
# ---------------------------------------------------------------------------
def report():
    """Titles with untagged tracks, and those that were tagged here."""
    with _session() as conn:
        conn.execute(_SCHEMA)
        rows = conn.execute(
            "SELECT path, title, tracks, guesses, heard, written, written_at, error"
            " FROM homelab_audio_tags ORDER BY path"
        ).fetchall()
    open_titles, done_titles = {}, {}
    can_hear = speech_available()
    for row in rows:
        tracks = json.loads(row["tracks"])
        written = json.loads(row["written"])
        if "" in tracks and not _gone(row["path"]):
            guesses = json.loads(row["guesses"])
            found = {
                guesses.get(str(i), ("", ""))[0]
                for i, code in enumerate(tracks)
                if not code
            }
            entry = open_titles.setdefault(row["title"], _entry(row))
            entry["files"] += 1
            for code in found:
                entry["languages"][code] = entry["languages"].get(code, 0) + 1
            entry["pending"] += "" in found and can_hear and not row["heard"]
            entry["choice"] |= len(tracks) == 1
            entry["repack"] += Path(row["path"]).suffix.lower() == _REPACKED
            entry["by_name"] += any(how == "name" for _code, how in guesses.values())
            if row["error"]:
                entry["errors"][row["error"]] = entry["errors"].get(row["error"], 0) + 1
        if written:
            entry = done_titles.setdefault(row["title"], _entry(row))
            entry["files"] += 1
            entry["at"] = max(entry["at"] or "", row["written_at"] or "")
            for code in set(written.values()):
                entry["languages"][code] = entry["languages"].get(code, 0) + 1
    return {
        "titles": list(open_titles.values()),
        "written": list(done_titles.values()),
        "checked": bool(rows),
        "running": is_running(),
        "speech": can_hear,
        **_state,
    }


def _entry(row):
    title = Path(row["title"])
    return {
        "key": row["title"],
        "title": title.stem if row["title"] == row["path"] else title.name,
        "path": row["path"],
        "files": 0,
        "languages": {},  # "" counts files whose language is not certain
        "pending": 0,  # how many of those have not been listened to yet
        "choice": False,  # whether choosing a language by hand does anything
        "repack": 0,  # files that become an MKV when the language is written
        "by_name": 0,  # files whose language only the file name tells
        "errors": {},
        "at": None,
    }
