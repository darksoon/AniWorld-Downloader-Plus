"""Upgrade watch: better versions of what is already on disk.

Three cases are looked after:

* Films taken while still in cinemas. megakino and similar sites label a
  release "CAM", "TS/LINE" or "HD". A film downloaded below HD is remembered
  and its page is read again every few hours; once it says HD (or better than
  before), a push says so and, with the automatic swap on, the film is
  downloaded again.
* Episodes held with subtitles only, while the site now has the German dub.

* Every other film in the library, wherever it came from: library_upgrades.py.

A swap never loses the old file: it is renamed with UPGRADE_SUFFIX (which no
library scans), the new download is queued, and only the file that download
wrote replaces it, once ffprobe reads it with video and audio and at least
~90 % of the old length. Otherwise the old file goes back. A probe that fails
(storage hiccup, no ffprobe) never decides anything, the swap waits instead.

Films are swapped on their own when ANIWORLD_UPGRADE_AUTO is on, a few per run.
A dub and a film of the library are only offered. A dub replaces a German-subtitled file in a folder tied to
its series by hand, and only on a button press.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from ..logger import get_logger
from ..providers import normalize_url
from . import db

logger = get_logger(__name__)


def _env_float(name, default):
    try:
        return float(os.getenv(name, str(default)) or default)
    except ValueError:
        return float(default)


CHECK_HOURS = _env_float("ANIWORLD_UPGRADE_HOURS", 6)
UPGRADE_SUFFIX = ".upgrade"
MIN_SHARE = 0.9  # a new file this much shorter is no improvement
GIVE_UP = 14 * 24 * 3600  # a swap whose backup stays invisible this long
AUTO_SWAP_MAX = 3  # automatic swaps started per run
PARKED_GIVE_UP = 48 * 3600  # a swap whose download is parked this long rolls back
_BACKFILL_FILE = "homelab_upgrades_backfill.json"
DUB = "German Dub"
SUB = "German Sub"

KIND_QUALITY = "quality"
KIND_DUB = "dub"
KIND_LIBRARY = "library"  # library_upgrades.py

# watching: below the wanted version; available: a better one is out;
# queued: being swapped; done / failed / dismissed: finished
STATUSES = ("watching", "available", "queued", "done", "failed", "dismissed")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_upgrades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL,
    series_url TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    new_label TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'watching',
    language TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    custom_path_id INTEGER,
    folder TEXT NOT NULL DEFAULT '',
    where_ TEXT NOT NULL DEFAULT '',
    backup TEXT,
    old_duration REAL,
    queue_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    checked_at TEXT,
    found_at TEXT,
    swapped_at TEXT,
    last_error TEXT,
    detail TEXT,
    UNIQUE (kind, path)
)
"""

_lock = threading.Lock()
_run_lock = threading.Lock()
_swap_lock = threading.Lock()
_started = False
_last_run = None


def _now():
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _ensure(conn):
    conn.execute(_SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(homelab_upgrades)")}
    if "detail" not in columns:  # a table from before 5.12.36
        conn.execute("ALTER TABLE homelab_upgrades ADD COLUMN detail TEXT")


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def auto_swap_enabled():
    """Whether a better version is downloaded right away (default on)."""
    return os.getenv("ANIWORLD_UPGRADE_AUTO", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def auto_swap_all():
    """Swap library films and dubs on their own too, not only cinema copies.

    Off by default: these files were chosen by hand, the watched ones were not.
    """
    return os.getenv("ANIWORLD_UPGRADE_AUTO_ALL", "0").strip() == "1"


def dub_watch_enabled():
    return os.getenv("ANIWORLD_UPGRADE_DUB", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


# ---------------------------------------------------------------------------
# Quality labels
# ---------------------------------------------------------------------------
# Higher is better. megakino writes "<picture>/<sound>": "HD", "HD/MD",
# "TS/LINE", "CAM/MD", "TS/MIC". Only a clean picture with clean sound counts as
# the version to wait for; a sound marker (MD, MIC, LD, LINE: recorded in the
# cinema or from its sound line) keeps an HD picture below that.
RANK_HD = 3
_VIDEO = (
    (re.compile(r"webcam", re.IGNORECASE), 0),
    (re.compile(r"(?<![a-z])(hd\s*-?\s*)?cam(rip)?(?![a-z])|hdcam", re.IGNORECASE), 0),
    (
        re.compile(
            r"(?<![a-z])(hd)?ts(rip)?(?![a-z])|telesync|(?<![a-z])(hd)?tc(?![a-z])|telecine",
            re.IGNORECASE,
        ),
        1,
    ),
    (
        re.compile(
            r"screener|(?<![a-z])scr(?![a-z])|dvdscr|(?<![a-z])vhs(?![a-z])",
            re.IGNORECASE,
        ),
        2,
    ),
    (
        re.compile(
            r"(?<![a-z])(full\s*)?u?hd(tv|rip)?(?![a-z])|(?<![a-z])4k(?![a-z])|web|blu-?ray"
            r"|(?<![a-z])bd(rip)?(?![a-z])|(?<![a-z])dvd(rip|-?r)?(?![a-z])"
            r"|(?<![0-9])(480|576|720|1080|2160)p?(?![0-9])",
            re.IGNORECASE,
        ),
        RANK_HD,
    ),
)
_SOUND_MARKER = re.compile(r"(?<![a-z])(md|mic|ld|line)(?![a-z])", re.IGNORECASE)


def quality_rank(label):
    """0 cam, 1 telesync, 2 screener or HD with cinema sound, 3 clean HD.

    None when the label says nothing known. The lowest matching picture rank
    wins ("HD-CAM" is a camera copy); a sound marker caps HD at 2, so "HD/MD"
    keeps waiting for the clean copy and "TS/LINE" -> "HD/MD" is no swap.
    """
    text = (label or "").strip()
    if not text:
        return None
    ranks = [rank for pattern, rank in _VIDEO if pattern.search(text)]
    if not ranks:
        return None
    rank = min(ranks)
    if rank >= RANK_HD and _SOUND_MARKER.search(text):
        rank = RANK_HD - 1
    return rank


# Errors the API may show as they are; anything else becomes a generic text
PUBLIC_ERRORS = (
    "An older swap of this file is still open",
    "No such entry",
    "The file cannot be read right now; try again later",
    "The dub could not be queued",
    "The file is gone",
    "The length of the old file is unknown",
    "There is no better version yet",
    "This file is being swapped already",
    "This file is being swapped right now",
    "With language folders the dub would land elsewhere",
    "ffprobe is not available, the file cannot be judged",
)


def public_error(exc, fallback="The action could not be done"):
    """A fixed text for the API: never the text of an unexpected error."""
    text = str(exc)
    return next((m for m in PUBLIC_ERRORS if m == text), fallback)


def _quality_label(url):
    """The quality label a film page shows now, or None."""
    from ..providers import resolve_provider

    provider = resolve_provider(normalize_url(url))
    episode = provider.episode_cls(url=normalize_url(url))
    return getattr(episode, "quality_label", None)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def _row(row):
    return {key.rstrip("_"): row[key] for key in row.keys()}  # noqa: SIM118 - sqlite3.Row iterates values


def entries(include_finished=True):
    with db.session() as conn:
        _ensure(conn)
        sql = "SELECT * FROM homelab_upgrades"
        if not include_finished:
            sql += " WHERE status IN ('watching', 'available', 'queued')"
        rows = conn.execute(sql + " ORDER BY id DESC").fetchall()
    return [_row(r) for r in rows]


def get(entry_id):
    with db.session() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT * FROM homelab_upgrades WHERE id = ?", (entry_id,)
        ).fetchone()
    return _row(row) if row else None


def _update(entry_id, **values):
    if not values:
        return
    values = {("where_" if k == "where" else k): v for k, v in values.items()}
    columns = ", ".join(f"{key} = ?" for key in values)
    with db.session() as conn:
        _ensure(conn)
        conn.execute(
            f"UPDATE homelab_upgrades SET {columns} WHERE id = ?",  # nosec B608 - fixed column names
            (*values.values(), entry_id),
        )


def _upsert(kind, path, **values):
    """Insert or refresh the entry for one file; returns its id.

    A finished entry (done, dismissed, failed) for the same file is left
    alone: a failed swap is only tried again by hand.
    """
    path = str(path)
    with db.session() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT id, status FROM homelab_upgrades WHERE kind = ? AND path = ?",
            (kind, path),
        ).fetchone()
        if row and row["status"] in (
            "done",
            "dismissed",
            "queued",
            "failed",
            "available",
        ):
            return row["id"]  # "available" stays: no new push every run
        values = {("where_" if k == "where" else k): v for k, v in values.items()}
        if row:
            sets = ", ".join(f"{key} = ?" for key in values)
            conn.execute(
                f"UPDATE homelab_upgrades SET {sets}, status = 'watching',"  # nosec B608
                " last_error = NULL WHERE id = ?",
                (*values.values(), row["id"]),
            )
            return row["id"]
        columns = ", ".join(["kind", "path", *values])
        marks = ", ".join("?" for _ in range(len(values) + 2))
        cur = conn.execute(
            f"INSERT INTO homelab_upgrades ({columns}) VALUES ({marks})",  # nosec B608
            (kind, path, *values.values()),
        )
        return cur.lastrowid


def remove(entry_id):
    """Forget an entry that is no longer true. A running swap stays."""
    with db.session() as conn:
        _ensure(conn)
        conn.execute(
            "DELETE FROM homelab_upgrades WHERE id = ? AND status != 'queued'",
            (entry_id,),
        )


def dismiss(entry_id):
    """Stop watching one entry. A running swap is not touched."""
    entry = get(entry_id)
    if not entry:
        raise LookupError("No such entry")
    if entry["status"] == "queued":
        raise LookupError("This file is being swapped right now")
    _update(entry_id, status="dismissed")


def watch_again(entry_id):
    """Take an ignored entry back; the next check looks at it first."""
    entry = get(entry_id)
    if not entry or entry["status"] != "dismissed":
        raise LookupError("No such entry")
    _update(
        entry_id,
        status="watching",
        checked_at=None,
        found_at=None,
        new_label="",
        last_error=None,
    )


def forget_finished():
    with db.session() as conn:
        _ensure(conn)
        cur = conn.execute("DELETE FROM homelab_upgrades WHERE status = 'done'")
        return cur.rowcount


# ---------------------------------------------------------------------------
# Films: remember downloads below HD
# ---------------------------------------------------------------------------
def note_download(item, episode_url, path, episode=None):
    """Called by the worker after a successful download. Never raises.

    Only films from a site with a quality label are tracked, and only below HD.
    """
    try:
        if not path or not episode_url:
            return None
        label = None
        if episode is not None:
            try:
                if getattr(episode, "is_series", False):
                    return None  # an episode, its neighbours share the folder
                label = getattr(episode, "quality_label", None)
            except Exception:
                label = None
        rank = quality_rank(label)
        if rank is None or rank >= RANK_HD:
            return None
        entry_id = _upsert(
            KIND_QUALITY,
            path,
            title=str(item.get("title") or ""),
            source_url=normalize_url(episode_url),
            series_url=str(item.get("series_url") or ""),
            label=str(label),
            language=str(item.get("language") or ""),
            provider=str(item.get("provider") or ""),
            custom_path_id=item.get("custom_path_id"),
        )
        logger.info("upgrades: %s is %s, watching for a better copy", path, label)
        return entry_id
    except Exception:  # pragma: no cover - must never break a download
        logger.warning("upgrades: could not note %s", path, exc_info=True)
        return None


def _path_id_for(path):
    """(custom path id, root) of the library root holding ``path``.

    The queue row a film came from is often cleared already, the file itself
    always tells which library it lives in.
    """
    from . import paths

    path = Path(path)
    best = None
    for _name, path_id, root in paths.download_roots():
        root = Path(root)
        inside = root == path or root in path.parents
        if inside and (best is None or len(root.parts) > len(best[1].parts)):
            best = (path_id, root)
    return best or (None, None)


def _backfill_path():
    from ..config import ANIWORLD_CONFIG_DIR

    return Path(ANIWORLD_CONFIG_DIR) / _BACKFILL_FILE


def _backfill_seen():
    import json

    try:
        return set(json.loads(_backfill_path().read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def _backfill_remember(seen):
    import json

    try:
        _backfill_path().write_text(json.dumps(sorted(seen)), encoding="utf-8")
    except OSError:  # pragma: no cover - best effort
        logger.debug("upgrades: could not save the backfill list")


def backfill_films():
    """Track films downloaded before this watch existed. Returns the count.

    Each film page is read once, ever: the pages already asked are written down,
    so a restart does not ask the site for every film in the history again.
    """
    from . import history
    from .completeness import _pace

    added = 0
    seen = _backfill_seen()
    try:
        history._ensure()
        with db.session() as conn:
            _ensure(conn)
            known = {
                r[0]
                for r in conn.execute(
                    "SELECT path FROM homelab_upgrades WHERE kind = ?", (KIND_QUALITY,)
                )
            }
            rows = conn.execute(
                "SELECT h.title, h.series_url, h.episode_url, h.language, h.hoster,"
                " h.path, q.custom_path_id FROM homelab_download_history h"
                " LEFT JOIN download_queue q ON q.id = h.queue_id"
                " WHERE h.status = 'ok' AND h.path IS NOT NULL"
                " AND h.episode_url = h.series_url"
            ).fetchall()
    except Exception:
        logger.warning("upgrades: backfill could not read the history", exc_info=True)
        return 0
    for row in rows:
        path = row["path"]
        if path in known or row["episode_url"] in seen or not Path(path).is_file():
            continue
        known.add(path)
        _pace()
        try:
            label = _quality_label(row["episode_url"])
        except Exception as exc:
            logger.info("upgrades: no label for %s: %s", row["episode_url"], exc)
            continue
        if not label:
            continue  # maybe a challenge page: asked again on the next start
        seen.add(row["episode_url"])
        _backfill_remember(seen)
        rank = quality_rank(label)
        if rank is None or rank >= RANK_HD:
            continue
        _upsert(
            KIND_QUALITY,
            path,
            title=row["title"] or "",
            source_url=normalize_url(row["episode_url"]),
            series_url=row["series_url"] or "",
            label=str(label),
            language=row["language"] or "",
            provider=row["hoster"] or "",
            custom_path_id=_path_id_for(path)[0],
        )
        added += 1
    return added


# ---------------------------------------------------------------------------
# Episodes: subtitled files whose dub is out
# ---------------------------------------------------------------------------
def scan_dubs():
    """Find subtitled episodes of matched library folders whose dub is out.

    Only copies held as German Sub are looked at, file by file, and only in
    folders tied to their series by hand: a loose search match must never pull
    another series' episode over a file. A file whose languages cannot be read,
    or that is English, is never touched. With language separation the dub
    would land in another folder, so nothing is offered then.
    Returns the number of episodes that became available.
    """
    from . import autosync, completeness, paths, watchlist
    from .media import EPISODE_RE, episode_files_in_folder, episode_keys

    if paths.lang_separation_enabled():
        return 0
    report = completeness._load_report() or {}
    found = 0
    for row in report.get("results") or []:
        series_url = row.get("series_url")
        if not series_url or not watchlist.supported(series_url):
            continue
        if set(row.get("languages") or ()) != {SUB}:
            continue  # unknown, mixed, English or a dub already
        if not db.get_folder_match(row.get("folder")):
            continue
        if row.get("orphans"):
            continue  # numbered differently from the site: the URL may be wrong
        folder = _folder_path(row.get("folder"), row.get("where") or "")
        if folder is None:
            continue
        subbed = {}
        for key, files in episode_files_in_folder(folder).items():
            if key[0] == 0:
                continue
            for file in files:
                if len(episode_keys(file.name)) != 1:
                    continue
                if autosync._cached_languages(file) == {SUB}:
                    subbed[key] = file
        if not subbed:
            continue
        try:
            from .completeness import _pace

            _pace()
            _title, _poster, out = watchlist.available_episodes(series_url, DUB)
        except Exception as exc:
            logger.info("upgrades: could not read %s: %s", series_url, exc)
            continue
        out = {normalize_url(u) for u in out}
        base = str(series_url).rstrip("/")
        for (season, number), file in subbed.items():
            url = normalize_url(f"{base}/staffel-{season}/episode-{number}")
            if url not in out:
                continue
            marker = EPISODE_RE.search(file.name)
            if not marker:
                continue
            entry_id = _upsert(
                KIND_DUB,
                file,
                title=row.get("matched_title") or row.get("folder") or "",
                source_url=url,
                series_url=normalize_url(series_url),
                label=", ".join(sorted(autosync._cached_languages(file))),
                new_label=DUB,
                language=DUB,
                folder=row.get("folder") or "",
                where=row.get("where") or "",
            )
            entry = get(entry_id)
            if entry and entry["status"] == "watching":
                _update(entry_id, status="available", found_at=_now())
                found += 1
    return found


def _folder_path(folder_name, where):
    from . import paths
    from .completeness import _title_folders

    for folder, label, _path_id in _title_folders(paths.download_roots()):
        if folder.name == folder_name and (label or "") == (where or ""):
            return folder
    return None


# ---------------------------------------------------------------------------
# The periodic check
# ---------------------------------------------------------------------------
def _push(event, german, english):
    try:
        from . import telegram

        telegram.push(event, german, english)
    except Exception:
        logger.warning("upgrades: push failed", exc_info=True)


def _base_url():
    from . import telegram

    return telegram.base_url()


def check_films():
    """Read the page of every watched film again. Returns the newly better ones."""
    from .completeness import _pace

    better = []
    for entry in entries(include_finished=False):
        if entry["kind"] != KIND_QUALITY or entry["status"] != "watching":
            continue
        path = Path(entry["path"])
        if not path.is_file():
            # Only a folder that is there but lacks the film means it is gone;
            # a missing folder may be a storage branch that is away right now
            if path.parent.is_dir():
                _update(entry["id"], status="dismissed", last_error="The file is gone")
            continue
        _pace()
        try:
            label = _quality_label(entry["source_url"])
        except Exception as exc:
            _update(entry["id"], checked_at=_now(), last_error=str(exc)[:300])
            continue
        now = get(entry["id"])
        if not now or now["status"] != "watching":
            continue  # ignored or removed while its page was loading
        rank, old = quality_rank(label), quality_rank(entry["label"])
        updates = {"checked_at": _now(), "last_error": None}
        if rank is not None and old is not None and rank > old and rank >= RANK_HD:
            updates.update(status="available", new_label=str(label), found_at=_now())
            better.append({**entry, "new_label": str(label)})
        _update(entry["id"], **updates)
    return better


def run_check():
    """Films, then dubs; pushes what is new and swaps when that is on."""
    global _last_run
    if not _run_lock.acquire(blocking=False):
        return None
    try:
        better = check_films()
        for entry in better:
            _push(
                "better",
                f"🎬 {entry['title']} gibt es jetzt in {entry['new_label']} "
                f"(bisher {entry['label']}).\n{_base_url()}/improve#better",
                f"🎬 {entry['title']} is now out in {entry['new_label']} "
                f"(so far {entry['label']}).\n{_base_url()}/improve#better",
            )
        dubs = 0
        if dub_watch_enabled():
            try:
                dubs = scan_dubs()
            except Exception:
                logger.exception("upgrades: dub scan failed")
        if dubs:
            _push(
                "dub",
                f"🎙️ {dubs} Folge(n) aus deiner Bibliothek gibt es jetzt auf Deutsch."
                f"\n{_base_url()}/improve#better",
                f"🎙️ {dubs} episode(s) of your library are now out in German."
                f"\n{_base_url()}/improve#better",
            )
        found = []
        try:
            from . import library_upgrades

            found = library_upgrades.run()
        except Exception:
            logger.exception("upgrades: library check failed")
        if found:
            names = ", ".join(e["title"] for e in found[:5])
            rest = len(found) - 5
            more = f" und {rest} weitere" if rest > 0 else ""
            more_en = f" and {rest} more" if rest > 0 else ""
            _push(
                "better",
                f"🎬 Bessere Fassung gefunden: {names}{more}."
                f"\nTauschen: {_base_url()}/improve#better",
                f"🎬 Better version found: {names}{more_en}."
                f"\nSwap: {_base_url()}/improve#better",
            )
        swapped = 0
        from . import queue_pause

        if auto_swap_enabled() and not queue_pause.blocked():
            # A few per run; library films and dubs wait for the button
            # unless they are switched on as well
            for entry in entries(include_finished=False):
                if swapped >= AUTO_SWAP_MAX:
                    break
                if entry["status"] != "available":
                    continue
                if entry["kind"] != KIND_QUALITY and not auto_swap_all():
                    continue
                try:
                    start_swap(entry["id"])
                    swapped += 1
                except LookupError as exc:
                    _update(entry["id"], last_error=str(exc)[:300])
        _last_run = _now()
        return {
            "better_films": len(better),
            "dubs": dubs,
            "swapped": swapped,
            "library": len(found),
        }
    finally:
        _run_lock.release()


def last_run():
    return _last_run


def is_running():
    return _run_lock.locked()


def start_check():
    if _run_lock.locked():
        return False
    threading.Thread(
        target=run_check, name="aniworld-upgrades-now", daemon=True
    ).start()
    return True


def _loop():
    time.sleep(300)  # after the worker, the watch list and AutoSync settled
    try:
        backfill_films()
    except Exception:
        logger.exception("upgrades: backfill failed")
    while True:
        try:
            run_check()
        except Exception:
            logger.exception("upgrades: run failed")
        time.sleep(max(0.5, CHECK_HOURS) * 3600)


def ensure_started():
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="aniworld-upgrades", daemon=True).start()


# ---------------------------------------------------------------------------
# Swapping a file
# ---------------------------------------------------------------------------
# The same rules as a broken file's repair (completeness.py): only a probe that
# ran decides, the new file must read with video and audio and be about as long
# as the old one, and only the file the swap's own download wrote counts.


def _probe(path):
    from .completeness import _probe_fresh

    return _probe_fresh(path)


def swapping_urls():
    """Episode URLs whose file is moved aside right now: not missing, busy."""
    with db.session() as conn:
        _ensure(conn)
        rows = conn.execute(
            "SELECT source_url FROM homelab_upgrades WHERE status = 'queued'"
        ).fetchall()
    return {normalize_url(r[0]) for r in rows if r[0]}


def start_swap(entry_id):
    """Queue the better version of a file. Raises LookupError.

    A film stays in place until its download starts (``begin``): several swaps
    wait in line for hours, and it can be watched until then. A subtitled
    episode moves aside at once, or the queue would call the dub present.

    The lock covers only the decision and the rename; queueing (which may load
    the series page) runs outside it so the worker's settle never waits on it.
    """
    from . import filehealth, paths
    from .completeness import _reads_ok, _unjudged

    with _swap_lock:
        entry = get(entry_id)
        if not entry:
            raise LookupError("No such entry")
        if entry["status"] == "queued":
            raise LookupError("This file is being swapped already")
        if entry["status"] not in ("available", "failed") or not entry["source_url"]:
            raise LookupError("There is no better version yet")
        if entry["kind"] == KIND_DUB and paths.lang_separation_enabled():
            raise LookupError("With language folders the dub would land elsewhere")
        target = Path(entry["path"])
        if not target.is_file():
            raise LookupError("The file is gone")
        backup = target.with_name(target.name + UPGRADE_SUFFIX)
        if backup.exists():
            raise LookupError("An older swap of this file is still open")
        if not filehealth.available():
            raise LookupError("ffprobe is not available, the file cannot be judged")
        probe = _probe(target)
        if _unjudged(probe):
            raise LookupError("The file cannot be read right now; try again later")
        old_duration = float(probe.get("duration") or 0) if _reads_ok(probe) else 0.0
        if entry["kind"] == KIND_LIBRARY and old_duration <= 0:
            old_duration = _planned_length(entry)
        if old_duration <= 0:
            raise LookupError("The length of the old file is unknown")
        previous = entry["status"]
        _update(
            entry_id,
            status="queued",
            backup=str(backup),
            old_duration=old_duration,
            swapped_at=_now(),
            queue_id=None,
            last_error=None,
        )
        if entry["kind"] == KIND_DUB:
            try:
                os.rename(target, backup)
            except OSError as exc:
                _update(
                    entry_id, status=previous, backup=None, last_error=str(exc)[:300]
                )
                raise LookupError(str(exc)) from exc
    try:
        queue_id = _queue(entry)
    except BaseException as exc:
        with _swap_lock:
            if backup.exists() and not target.exists():
                os.rename(backup, target)
            _update(entry_id, status=previous, backup=None, last_error=str(exc)[:300])
        if isinstance(exc, LookupError):
            raise
        raise LookupError(str(exc)) from exc
    _update(entry_id, queue_id=queue_id)
    from . import worker

    worker.ensure_started()
    logger.info("upgrades: swapping %s (queue %s)", target, queue_id)
    return queue_id


def begin(item, url):
    """Move the old film aside, right before its new version is downloaded."""
    if item.get("source") != "upgrade":
        return
    with _swap_lock:
        for entry in entries(include_finished=False):
            if entry["status"] != "queued" or not entry.get("backup"):
                continue
            # No queue id yet: the worker was faster than start_swap
            if entry["queue_id"] != item["id"] and not (
                entry["queue_id"] is None and entry["source_url"] == url
            ):
                continue
            target, backup = Path(entry["path"]), Path(entry["backup"])
            if target.is_file() and not backup.exists():
                os.rename(target, backup)
                _update(entry["id"], swapped_at=_now())


def occupied(item, path):
    """True when a swap's download would land on a file that was there before.

    It would be merged into that file, which then counts as the swap's own
    copy and is deleted when it turns out to be no better.
    """
    if item.get("source") != "upgrade" or path is None:
        return False
    try:
        queued = datetime.strptime(item["created_at"], "%Y-%m-%d %H:%M:%S")
        written = Path(path).stat().st_mtime
    except (KeyError, OSError, TypeError, ValueError):
        return False
    return written < queued.replace(tzinfo=UTC).timestamp()


def retry_swap(queue_id):
    """Swap again when this queue item was a swap that failed.

    Its old file is back in place, so running the bare download again would
    leave both copies side by side. None when the item is no such swap, else
    the id of the new queue item. Raises LookupError like start_swap. An older
    failed try of the same film counts too, whatever became of it since.
    """
    item = db.get_queue_item(queue_id)
    with db.session() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT id FROM homelab_upgrades WHERE queue_id = ? AND status = 'failed'",
            (queue_id,),
        ).fetchone()
        if not row and item and item.get("source") == "upgrade":
            urls = item["episodes"]
            urls = json.loads(urls) if isinstance(urls, str) else urls
            row = conn.execute(
                "SELECT id FROM homelab_upgrades WHERE source_url = ?"
                " ORDER BY status = 'done', id DESC",
                (urls[0] if urls else "",),
            ).fetchone()
    if not row:
        return None
    new_id = start_swap(row[0])
    if new_id != queue_id:
        db.remove_from_queue(queue_id)
    return new_id


def _planned_length(entry):
    """Length for a broken library film: what its nfo or the new stream says."""
    from .library_upgrades import detail_of

    detail = detail_of(entry)
    if detail.get("reason") != "broken":
        return 0.0
    minutes = detail.get("runtime") or 0
    return float(minutes * 60 or (detail.get("new") or {}).get("duration") or 0)


def _queue(entry):
    if entry["kind"] in (KIND_QUALITY, KIND_LIBRARY):
        from .autosync import _default_provider

        # The library the file lives in, not the one the old queue row named
        path_id = _path_id_for(entry["path"])[0]
        return db.add_to_queue(
            title=entry["title"],
            series_url=entry["series_url"] or entry["source_url"],
            episodes=[entry["source_url"]],
            language=entry["language"] or DUB,
            provider=entry["provider"] or _default_provider(),
            custom_path_id=path_id,
            source="upgrade",
        )
    from . import autosync

    row = autosync.queue_missing(
        entry["folder"],
        entry["where"] or None,
        [entry["source_url"]],
        source="upgrade",
        language=DUB,
    )
    if row.get("status") != "queued":
        raise LookupError(row.get("reason") or "The dub could not be queued")
    return row.get("queue_id")


def _written_files(entry):
    """Files the swap's download wrote, from the download history.

    Without a queue id (a crash right after queueing) the history is read by
    the episode URL from the moment the swap began.
    """
    from . import history

    try:
        history._ensure()
        with db.session() as conn:
            if entry.get("queue_id"):
                rows = conn.execute(
                    "SELECT path FROM homelab_download_history WHERE queue_id = ?"
                    " AND status = 'ok' AND path IS NOT NULL ORDER BY id DESC",
                    (entry["queue_id"],),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT path FROM homelab_download_history WHERE episode_url = ?"
                    " AND finished_at >= ? AND status = 'ok' AND path IS NOT NULL"
                    " ORDER BY id DESC",
                    (entry.get("source_url") or "", entry.get("swapped_at") or ""),
                ).fetchall()
    except Exception:
        logger.warning("upgrades: could not read the history", exc_info=True)
        return None
    backup = str(entry.get("backup") or "")
    _path_id, root = _path_id_for(entry["path"])
    found = []
    for row in rows:
        path = Path(row["path"])
        if str(path) == backup or path in found or not path.is_file():
            continue
        if root is not None and _path_id_for(path)[1] != root:
            continue  # landed in another library: not a replacement here
        found.append(path)
    return found


def _queue_item(entry):
    queue_id = entry.get("queue_id")
    if not queue_id:
        return None
    try:
        return db.get_queue_item(queue_id)
    except Exception:
        return None


def _still_running(entry):
    from . import worker

    queue_id = entry.get("queue_id")
    if queue_id and worker.current_item_id == queue_id:
        return True
    item = _queue_item(entry)
    if item and item.get("status") in ("queued", "running"):
        return True
    return db.episode_url_active(entry.get("source_url") or "")


QUEUE_GRACE = 600  # seconds a swap may take from moving aside to being queued


def _age(entry):
    """Seconds since the swap began; large when unknown."""
    try:
        since = datetime.strptime(entry["swapped_at"], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return float("inf")
    return time.time() - since.replace(tzinfo=UTC).timestamp()


def _age_of(path):
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return float("inf")


def _parked_too_long(entry):
    """The swap's download sat parked (an unsolved captcha) for two days."""
    item = _queue_item(entry)
    if not item or not item.get("parked") or item.get("source") != "upgrade":
        return False
    try:
        since = datetime.strptime(entry["swapped_at"], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return False
    return time.time() - since.replace(tzinfo=UTC).timestamp() > PARKED_GIVE_UP


def settle_swaps():
    """Finish swaps whose download is over. Returns (replaced, restored)."""
    replaced = restored = 0
    with _swap_lock:
        for entry in entries():
            if not entry.get("backup"):
                continue
            if entry["status"] == "done":
                _drop_old_copy(entry)
            if entry["status"] != "queued":
                continue
            try:
                outcome = _settle(entry)
            except Exception:
                logger.exception("upgrades: could not settle %s", entry["path"])
                continue
            if outcome is True:
                replaced += 1
            elif outcome is False:
                restored += 1
    return replaced, restored


def _drop_old_copy(entry):
    """The app stopped right after a swap: its old file is still to delete."""
    backup = Path(entry["backup"])
    try:
        if (
            not backup.name.endswith(UPGRADE_SUFFIX)
            or not Path(entry["path"]).is_file()
        ):
            return
        backup.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("upgrades: could not remove %s: %s", backup, exc)
        return
    _update(entry["id"], backup=None, last_error=None)


def _restore(entry, reason, written=()):
    backup, original = Path(entry["backup"]), Path(entry["path"])
    os.replace(backup, original)  # over a worse new copy under the same name
    # A worse copy the swap's own download wrote under another name would
    # otherwise sit beside the old one as a duplicate
    for path in written:
        if path != original and path.is_file():
            try:
                path.unlink()
                _prune_old_folder(path, original)
            except OSError:
                logger.warning("upgrades: could not remove %s", path)
    _update(entry["id"], status="failed", backup=None, last_error=reason)
    return False


def _settle(entry):
    """True: replaced. False: old file is back. None: undecided, ask again later."""
    from . import autosync, filehealth
    from .completeness import _reads_ok, _unjudged

    backup = Path(entry["backup"])
    original = Path(entry["path"])
    if not entry.get("queue_id") and _age(entry) < QUEUE_GRACE:
        return None  # moved aside a moment ago, its download is being queued
    if _still_running(entry):
        if backup.exists() and _parked_too_long(entry):
            # Nobody solved the captcha: the film is not hidden any longer
            try:
                db.remove_from_queue(entry["queue_id"])
            except Exception:
                logger.warning("upgrades: could not remove parked item", exc_info=True)
                return None
            return _restore(entry, "The download waited for a captcha too long")
        return None
    if not backup.exists():
        if original.exists():
            _update(
                entry["id"],
                status="failed",
                backup=None,
                last_error="The swap was called off; the old file is in place",
            )
            return False
        # Gone from sight but not back: maybe a storage branch is missing
        try:
            since = datetime.strptime(entry["swapped_at"], "%Y-%m-%d %H:%M:%S")
            if time.time() - since.replace(tzinfo=UTC).timestamp() < GIVE_UP:
                return None
        except (TypeError, ValueError):
            pass
        _update(
            entry["id"], status="failed", backup=None, last_error="Old file missing"
        )
        return False
    if not filehealth.available():
        return None
    written = _written_files(entry)
    if written is None:
        return None
    if not written and original.is_file() and _age_of(original) < _age(entry):
        # Written after the swap began but missing from the history (it never
        # stops a download): it is the swap's own file, judge it instead of
        # laying the old copy over it.
        written = [original]
    old_probe = _probe(backup)
    if _unjudged(old_probe):
        return None  # a failed probe must never make the old file look empty
    old_length = max(
        float(old_probe.get("duration") or 0), float(entry.get("old_duration") or 0)
    )
    if old_length <= 0:
        return None
    for path in written:
        probe = _probe(path)
        if _unjudged(probe):
            return None
        if (
            not _reads_ok(probe)
            or float(probe.get("duration") or 0) < old_length * MIN_SHARE
        ):
            continue
        if entry["kind"] == KIND_DUB:
            labels = autosync.languages_from_probe(path)
            # a dub muxed into a subtitled file is no dub file
            if DUB not in labels or SUB in labels:
                continue
        if entry["kind"] == KIND_LIBRARY:
            from . import library_upgrades

            verdict = library_upgrades.keeps_promise(entry, path)
            if verdict is None:
                return None
            if not verdict:
                continue
        updates = {"status": "done", "path": str(path)}
        if entry["kind"] in (KIND_QUALITY, KIND_LIBRARY):
            updates["label"] = entry.get("new_label") or entry["label"]
        if str(path) != str(original):
            with db.session() as conn:
                conn.execute(
                    "DELETE FROM homelab_upgrades WHERE kind = ? AND path = ? AND id != ?",
                    (entry["kind"], str(path), entry["id"]),
                )
        _update(entry["id"], **updates)  # written down before the old file goes
        try:
            backup.unlink()
        except OSError as exc:
            _update(
                entry["id"], last_error=f"Old copy left as {backup.name}: {exc}"[:300]
            )
        else:
            _update(entry["id"], backup=None)
            if entry["kind"] == KIND_LIBRARY:
                path = _move_home(entry, original, path)
            _prune_old_folder(original, path)
        logger.info("upgrades: %s replaced by %s", backup, path)
        _push(
            "better",
            f"✅ {entry['title']}: bessere Version ist da, die alte Datei ist gelöscht.",
            f"✅ {entry['title']}: the better version is in, the old file is deleted.",
        )
        return True
    reason = (
        "The new download was not better; the old file is back"
        if written
        else "The download failed; the old file is back"
    )
    return _restore(entry, reason, written)


def _move_home(entry, original, path):
    """The new film goes into the library's own folder; the records follow."""
    from .library_upgrades import move_home

    home = move_home(original, path, time.time() - _age(entry))
    if home == path:
        return path
    with db.session() as conn:
        conn.execute(
            "UPDATE homelab_download_history SET path = ? WHERE path = ?",
            (str(home), str(path)),
        )
    _update(entry["id"], path=str(home))
    return home


def _prune_old_folder(original, new_path):
    """A film that landed in another folder leaves its old one empty behind."""
    folder = original.parent
    if folder == new_path.parent:
        return
    try:
        if not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass


def pending():
    with db.session() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT COUNT(*) FROM homelab_upgrades WHERE status = 'queued'"
            " OR (status = 'done' AND backup IS NOT NULL)"
        ).fetchone()
    return bool(row and row[0])
