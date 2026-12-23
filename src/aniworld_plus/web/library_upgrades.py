"""Better copies for films that are already in the library.

``upgrades.py`` watches what this tool downloaded itself. This module looks at
every film on disk, wherever it came from, and finds the ones worth replacing:

* cam      filmed or recorded in a cinema (CAM, telesync), by the file name
* sound    a clean picture with cinema sound (LD, MD, line, mic)
* low      less than 1080p
* broken   ffprobe cannot read the file at all

For those the film sites are searched. A hit only counts when title and year
fit, the page names no cinema copy, and the stream itself was measured: sites
write "1080p" over 720p streams, so the label alone decides nothing. A larger
picture at a much lower bitrate is no gain either and is not offered.

Nothing here replaces a file on its own. A hit is offered on the watch list
page and swapped by ``upgrades.start_swap`` on a button press.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from ..logger import get_logger
from . import db

logger = get_logger(__name__)

KIND_LIBRARY = "library"
TARGET_CLASS = 1080
SITES = ("megakino", "filmpalast", "moflix", "filmo")
PER_RUN = 40  # films searched per run
RECHECK_HOURS = {"cam": 24, "sound": 24, "broken": 24, "low": 7 * 24}
PROVIDERS_PER_PAGE = 3
PROBE_TIMEOUT = 40
# HEVC and AV1 need far fewer bits than H.264 for the same picture
CODEC_WEIGHT = {"hevc": 1.7, "av1": 2.0, "vp9": 1.5}
MIN_LENGTH, MAX_LENGTH = 0.93, 1.08  # new length / old length

_VIDEO_SUFFIXES = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".webm", ".wmv")
_LEFTOVER_SUFFIXES = (".nfo", ".jpg", ".jpeg", ".png", ".webp")
_EPISODE_RE = re.compile(r"(?i)(?<![a-z0-9])s\d{1,3}\s*e\d{1,4}(?!\d)")
_YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
_CUT_RE = re.compile(
    r"(?i)\s*[(\[](?:extended|uncut|unrated|remastered|recut|director'?s cut|kinofassung)"
    r"(?: (?:cut|edition|version))?[)\]]"
)
_LONGER_CUT_RE = re.compile(r"(?i)(?<![a-z])(extended|uncut|unrated|director'?s)")


def enabled():
    return os.getenv("ANIWORLD_UPGRADE_LIBRARY", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------
def size_class(width, height):
    """2160, 1080, 720 or 480 by width or height: films are cropped (1920x804)."""
    width, height = int(width or 0), int(height or 0)
    if width >= 3000 or height >= 1900:
        return 2160
    if width >= 1800 or height >= 1000:
        return 1080
    if width >= 1200 or height >= 700:
        return 720
    return 480 if width or height else 0


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


_PROBE_FIELDS = (
    "format=duration,bit_rate:stream=codec_type,codec_name,width,height,channels"
    ":stream_tags=language:stream_disposition=attached_pic"
)


# Hosts name their segments .aac, .jpg or nothing at all; ffprobe refuses those
# unless told otherwise. The second option is unknown before ffmpeg 7.1.1.
_HLS_OPTIONS = (
    ("-allowed_extensions", "ALL", "-extension_picky", "0"),
    ("-allowed_extensions", "ALL"),
)


def _ffprobe(target, headers=None):
    """ffprobe's JSON for a file or stream, plus the error text ("" when fine)."""
    if ".m3u8" not in str(target):
        return _run_ffprobe(target, headers)
    for options in _HLS_OPTIONS:
        data, error = _run_ffprobe(target, headers, options)
        if "extension_picky" not in error:
            break
    return data, error


def _run_ffprobe(target, headers=None, options=()):
    command = ["ffprobe", "-v", "error", *options]
    if headers:
        lines = "".join(
            f"{key}: {value}\r\n"
            for key, value in headers.items()
            if key.lower() != "accept-encoding"
        )
        command += ["-headers", lines]
    command += [
        "-show_entries",
        _PROBE_FIELDS,
        "-of",
        "json",
        str(target),
    ]
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=PROBE_TIMEOUT, check=False
        )
    except FileNotFoundError:
        return {}, "ffprobe missing"
    except subprocess.TimeoutExpired:
        return {}, "probe timed out"
    if done.returncode != 0:
        return {}, (done.stderr or "").strip()[:200] or "unreadable"
    try:
        return json.loads(done.stdout or "{}"), ""
    except ValueError:
        return {}, "unreadable"


def _facts(data):
    """What matters of a probe: the largest picture, the sound, length, bitrate."""
    streams = data.get("streams") or []
    videos = [
        s
        for s in streams
        if s.get("codec_type") == "video"
        and not (s.get("disposition") or {}).get("attached_pic")
    ]
    video = max(videos, key=lambda s: int(s.get("width") or 0), default={})
    audio = []
    for stream in streams:
        if stream.get("codec_type") == "audio":
            language = (stream.get("tags") or {}).get("language") or "und"
            sound = [language, int(stream.get("channels") or 0)]
            if sound not in audio:
                audio.append(sound)
    form = data.get("format") or {}
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "codec": video.get("codec_name") or "",
        "bitrate": int(_number(form.get("bit_rate"))),
        "duration": _number(form.get("duration")),
        "audio": audio,
    }


_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_media_facts (
    path TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    facts TEXT NOT NULL
)
"""


def measure_file(path):
    """Facts of a file, cached by size and mtime. None when it cannot be judged.

    A file that is there but unreadable gives {"broken": True}; a storage
    hiccup, a timeout or a missing ffprobe gives None.
    """
    from . import filehealth

    path = Path(path)
    try:
        info = path.stat()
    except OSError:
        return None
    with db.session() as conn:
        conn.execute(_CACHE_SCHEMA)
        row = conn.execute(
            "SELECT size, mtime, facts FROM homelab_media_facts WHERE path = ?",
            (str(path),),
        ).fetchone()
    if row and row["size"] == info.st_size and abs(row["mtime"] - info.st_mtime) < 1:
        return json.loads(row["facts"])
    data, error = _ffprobe(path)
    if error:
        if error in ("ffprobe missing", "probe timed out") or filehealth.is_io_error(
            error
        ):
            return None
        logger.info("library upgrades: %s cannot be read: %s", path, error)
        return {"broken": True}  # never cached: asked again
    facts = _facts(data)
    if not facts["width"] or facts["duration"] <= 0:
        return None
    if not facts["bitrate"]:
        facts["bitrate"] = int(info.st_size * 8 / facts["duration"])
    with db.session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO homelab_media_facts (path, size, mtime, facts)"
            " VALUES (?, ?, ?, ?)",
            (str(path), info.st_size, info.st_mtime, json.dumps(facts)),
        )
    return facts


_INF_RE = re.compile(r"#EXT-X-STREAM-INF:(.*)")


def playlist_bitrate(text):
    """Average bitrate of the best variant in an HLS master playlist, or 0.

    BANDWIDTH alone is the peak and flatters the stream, so it only counts at
    two thirds when no average is given.
    """
    best = (0, 0)
    for line in _INF_RE.findall(text or ""):
        average = re.search(r"AVERAGE-BANDWIDTH=(\d+)", line)
        peak = re.search(r"(?<!-)BANDWIDTH=(\d+)", line)
        width = re.search(r"RESOLUTION=(\d+)x", line)
        rate = int(average[1]) if average else int(int(peak[1]) / 1.5) if peak else 0
        best = max(best, (int(width[1]) if width else 0, rate))
    return best[1]


def measure_stream(url, headers=None):
    """Facts of a remote stream; raises LookupError when it does not play."""
    from ..config import GLOBAL_SESSION

    data, error = _ffprobe(url, headers)
    if error:
        raise LookupError(error)
    facts = _facts(data)
    if not facts["width"]:
        raise LookupError("no video in the stream")
    if ".m3u8" in urlsplit(url).path:
        facts["bitrate"] = 0  # ffprobe has no usable number for a playlist
        try:
            plain = {**(headers or {}), "Accept-Encoding": "identity"}
            text = GLOBAL_SESSION.get(url, headers=plain, timeout=20).text
            facts["bitrate"] = playlist_bitrate(text)
        except Exception as exc:
            logger.debug("library upgrades: no playlist bitrate: %s", exc)
    return facts


def _weight(facts):
    return facts.get("bitrate", 0) * CODEC_WEIGHT.get(facts.get("codec"), 1.0)


# ---------------------------------------------------------------------------
# Which films
# ---------------------------------------------------------------------------
def release_rank(filename):
    """quality_rank of a release name; only what follows the year is read.

    Before it stands the title, and "Walk the Line" is no line recording.
    """
    from .upgrades import quality_rank

    stem = Path(filename).stem
    years = list(_YEAR_RE.finditer(stem))
    if not years:
        strong = re.search(
            r"(?i)(?<![a-z])(camrip|hdcam|telesync|hdts|telecine)(?![a-z])", stem
        )
        return quality_rank(strong[1]) if strong else None
    return quality_rank(stem[years[-1].end() :])


def _judge_file(path, facts):
    """(reason, label) when the film should be replaced, else None."""
    from .upgrades import RANK_HD

    if facts.get("broken"):
        return "broken", "Defekt"
    rank = release_rank(Path(path).name)
    if rank is not None and rank < 2:
        return "cam", "CAM" if rank == 0 else "TS"
    if rank is not None and rank < RANK_HD:
        return "sound", "HD/LD"
    current = size_class(facts["width"], facts["height"])
    if current and current < TARGET_CLASS:
        return "low", "720p" if current == 720 else "SD"
    return None


def _nfo(folder):
    """(titles, year, imdb id, runtime in minutes) from movie.nfo."""
    from .media import nfo_titles

    titles = [re.sub(r"\s*\(\d{4}\)$", "", t) for t in nfo_titles(folder)]
    try:
        text = (Path(folder) / "movie.nfo").read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        text = ""

    def field(tag, pattern):
        match = re.search(rf"<{tag}>\s*({pattern})\s*</{tag}>", text)
        return match[1] if match else None

    return (
        titles,
        int(field("year", r"\d{4}") or 0) or None,
        field("imdbid", r"tt\d+"),
        int(field("runtime", r"\d{1,3}") or 0),
    )


def films():
    """(file, folder) of every folder that holds exactly one film."""
    from . import paths

    seen = set()
    for base in paths.scan_bases():
        try:
            folders = [Path(e.path) for e in os.scandir(base) if e.is_dir()]
        except OSError:
            continue
        for folder in sorted(folders):
            if str(folder) in seen:
                continue
            seen.add(str(folder))
            try:
                names = [e.name for e in os.scandir(folder) if e.is_file()]
            except OSError:
                continue
            videos = [n for n in names if n.lower().endswith(_VIDEO_SUFFIXES)]
            if len(videos) != 1 or "tvshow.nfo" in names:
                continue
            if "movie.nfo" not in names and _EPISODE_RE.search(videos[0]):
                continue
            yield folder / videos[0], folder


def scan():
    """Bring the entries in line with the disk. Returns how many are open."""
    from . import upgrades

    known = {e["path"]: e for e in upgrades.entries() if e["kind"] == KIND_LIBRARY}
    others = {
        e["path"]
        for e in upgrades.entries(include_finished=False)
        if e["kind"] == upgrades.KIND_QUALITY
    }
    wanted = 0
    for path, folder in films():
        entry = known.pop(str(path), None)
        if str(path) in others or (entry and entry["status"] == "queued"):
            continue
        facts = measure_file(path)
        if facts is None:
            continue
        verdict = _judge_file(path, facts)
        if verdict is None:
            if entry and entry["status"] in ("watching", "available", "failed"):
                upgrades.remove(entry["id"])
            continue
        wanted += 1
        if entry and entry["status"] != "watching":
            continue
        titles, year, imdb, runtime = _nfo(folder)
        name_year = _YEAR_RE.findall(folder.name)
        folder_title = re.sub(r"\s*[(\[].*$", "", folder.name).strip()
        titles = list(dict.fromkeys([*titles, folder_title]))
        detail = {
            "reason": verdict[0],
            "old": facts,
            "titles": [t for t in titles if t],
            "year": year or (int(name_year[-1]) if name_year else None),
            "imdb": imdb,
            "runtime": runtime,
        }
        upgrades._upsert(
            KIND_LIBRARY,
            path,
            title=titles[0] if titles else folder.name,
            source_url="",
            label=verdict[1],
            language=upgrades.DUB,
            detail=json.dumps(detail, ensure_ascii=False),
        )
    for path, entry in known.items():
        # Renamed or deleted by hand; a missing folder may be a branch that is
        # away right now, so the parent has to be there
        if entry["status"] in ("watching", "available", "failed"):
            gone = Path(path)
            if gone.parent.parent.is_dir() and not gone.exists():
                upgrades.remove(entry["id"])
    return wanted


# ---------------------------------------------------------------------------
# Finding a better copy
# ---------------------------------------------------------------------------
def _titles_fit(wanted, found):
    """ "exact", "part" (one is the other plus a subtitle) or None."""
    from ..models.common.titles import _loose_key

    key = _loose_key(_CUT_RE.sub("", found))
    keys = [_loose_key(_CUT_RE.sub("", t)) for t in wanted]
    keys = [k for k in keys if k]
    if not key or not keys:
        return None
    if key in keys:
        return "exact"
    for other in keys:
        short, long = sorted((key, other), key=len)
        if len(short) >= 5 and long.startswith(short):
            return "part"
    return None


def _page_label(site, episode):
    """The page's own word on the release: a label or a release name."""
    if site == "megakino":
        return episode.quality_label or ""
    if site == "filmpalast":
        match = re.search(
            r"id=[\"']release_text[\"'][^>]*>\s*([^<&]+)", episode._html or ""
        )
        return match[1].strip() if match else ""
    if site == "moflix":
        videos = (episode._title_data or {}).get("videos") or []
        labels = [
            str(v.get("quality") or "")
            for v in videos
            if v.get("quality") and (v.get("language") or "de") == "de"
        ]
        # one page can mix copies: the worst label speaks for all of them
        from .upgrades import RANK_HD, quality_rank

        ranked = [(quality_rank(x), x) for x in labels]
        return min(
            ((r if r is not None else RANK_HD, x) for r, x in ranked), default=(0, "")
        )[1]
    return ""


def _label_ok(site, label, detail):
    """Whether the page rules out a cinema copy."""
    from .upgrades import RANK_HD, quality_rank

    if site == "filmpalast" and label:
        if not re.search(r"(?i)(?<![a-z])german(?![a-z])", label):
            return False
        rank = release_rank(label + ".mkv")
    else:
        rank = quality_rank(label)
    if rank is not None:
        return rank >= RANK_HD
    # A page without a word on it: only fine for films long out of cinemas
    year = detail.get("year")
    return bool(year) and year <= datetime.now(UTC).year - 2


def better(detail, new):
    """Whether measured facts beat the file on disk; the reason text if not."""
    old, reason = detail.get("old") or {}, detail.get("reason")
    new_class = size_class(new.get("width"), new.get("height"))
    length = old.get("duration") or 60 * (detail.get("runtime") or 0)
    if length and new.get("duration"):
        share = new["duration"] / length
        fits = MIN_LENGTH <= share <= MAX_LENGTH
        if not fits and reason == "cam" and detail.get("runtime"):
            # Whoever filmed it often left before the credits: the official
            # length counts as well, and the old file must not be the longer one
            official = new["duration"] / (60 * detail["runtime"])
            fits = share > 1 and 0.94 <= official <= 1.05
        if not fits:
            return False, "other length"
        if detail.get("long_cut") and share < 0.98:
            return False, "shorter cut"
    elif reason != "broken":
        return False, "length unknown"
    if reason == "broken":
        return new_class >= 720, "below 720p"
    old_class = size_class(old.get("width"), old.get("height"))
    if reason in ("cam", "sound"):
        # The clean copy is the gain; it must not cost the picture, though
        enough = new_class >= 720 and (reason == "cam" or new_class >= old_class)
        return enough, "below 720p" if reason == "cam" else "smaller picture"
    if new_class <= old_class:
        return False, f"only {new_class}p"
    if not new.get("bitrate"):
        return False, "bitrate unknown"
    if _weight(new) < _weight(old):
        return False, "lower bitrate"
    return True, ""


def _headers(provider):
    from ..config import PROVIDER_HEADERS_D

    return PROVIDER_HEADERS_D.get(provider) or {}


def _search_titles(detail):
    """What to type into the search: the German title, then the original."""
    titles = [_CUT_RE.sub("", t) for t in detail.get("titles") or []]
    return list(dict.fromkeys(titles))[:2]


def _pages(site, detail):
    """(title fit, url, episode) of the pages on one site that are this film."""
    from ..providers import normalize_url, resolve_provider
    from . import sitesearch
    from .completeness import _pace

    asked = set()
    for keyword in _search_titles(detail):
        _pace()
        hits = []
        for hit in sitesearch.search(site, keyword)[:15]:
            if re.search(r"(?i)\*?english\*?\s*$", hit["title"]):
                continue
            fit = _titles_fit(detail["titles"], hit["title"])
            if fit and hit["url"] not in asked:
                hits.append((fit != "exact", hit["url"], fit))
        found = False
        for _order, url, fit in sorted(hits)[:3]:
            asked.add(url)
            url = normalize_url(url)
            _pace()
            try:
                episode = resolve_provider(url).episode_cls(url=url)
                if getattr(episode, "is_series", False):
                    continue
                year = int(episode.release_year or 0)
            except Exception as exc:
                logger.info("library upgrades: %s: %s", url, exc)
                continue
            if not year or not detail.get("year") or abs(year - detail["year"]) > 1:
                continue
            if fit == "part" and year != detail["year"]:
                continue
            if site == "moflix" and detail.get("imdb"):
                imdb = (episode._title_data or {}).get("imdb_id")
                if imdb and imdb != detail["imdb"]:
                    continue
            found = True
            yield fit, url, episode
        if found:
            return


def _german_providers(site, episode):
    from ..config import Audio, Subtitles

    data = episode.provider_data
    if not hasattr(data, "get"):
        return []
    if site == "filmo":
        return list(episode.available_providers("German Dub"))
    german = data.get((Audio.GERMAN, Subtitles.NONE)) or {}
    return list(german)


def find(detail):
    """The best measured copy for one film, or None. Returns (hit, notes)."""
    from ..extractors import provider_functions
    from ..playwright.captcha import without_captcha
    from ..providers import resolve_provider

    best, notes = None, []
    with without_captcha():
        for site in SITES:
            try:
                for fit, url, episode in _pages(site, detail):
                    label = _page_label(site, episode)
                    if not _label_ok(site, label, detail):
                        notes.append(f"{site}: {label or 'no label'}")
                        continue
                    tried = 0
                    for provider in _german_providers(site, episode):
                        if tried >= PROVIDERS_PER_PAGE:
                            break
                        key = f"get_direct_link_from_{provider.lower()}"
                        if key not in provider_functions:
                            continue
                        tried += 1
                        try:
                            source = resolve_provider(url).episode_cls(
                                url=url,
                                selected_language="German Dub",
                                selected_provider=provider,
                            )
                            new = measure_stream(source.stream_url, _headers(provider))
                        except Exception as exc:
                            logger.info(
                                "library upgrades: %s %s: %s", url, provider, exc
                            )
                            notes.append(f"{site}/{provider}: no stream")
                            continue
                        good, why = better(detail, new)
                        if good and fit == "part" and not _same_length(detail, new):
                            good, why = False, "other length"
                        if not good:
                            notes.append(f"{site}/{provider}: {why}")
                            continue
                        score = (
                            min(size_class(new["width"], new["height"]), TARGET_CLASS),
                            _weight(new),
                        )
                        if best is None or score > best[0]:
                            best = (
                                score,
                                {
                                    "url": url,
                                    "site": site,
                                    "provider": provider,
                                    "facts": new,
                                },
                            )
            except Exception as exc:
                logger.info("library upgrades: %s failed: %s", site, exc)
                notes.append(f"{site}: {type(exc).__name__}")
    return (best[1] if best else None), notes


def _same_length(detail, new):
    """A looser title needs a tighter length."""
    length = (detail.get("old") or {}).get("duration") or 60 * (
        detail.get("runtime") or 0
    )
    return bool(length) and 0.95 <= new.get("duration", 0) / length <= 1.05


def _due(entry, now):
    if entry["status"] not in ("watching", "failed"):
        return False
    if not entry["checked_at"]:
        return entry["status"] == "watching"
    reason = detail_of(entry).get("reason")
    try:
        checked = datetime.strptime(entry["checked_at"], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return True
    age = now - checked.replace(tzinfo=UTC).timestamp()
    return age > RECHECK_HOURS.get(reason, 24) * 3600


def detail_of(entry):
    try:
        return json.loads(entry.get("detail") or "{}")
    except ValueError:
        return {}


_ORDER = {"broken": 0, "cam": 1, "sound": 2, "low": 3}


def run(limit=PER_RUN):
    """Scan, then search for the films whose turn it is. Returns the hits."""
    from . import upgrades

    if not enabled():
        return []
    scan()
    now = time.time()
    due = [
        e
        for e in upgrades.entries()
        if e["kind"] == KIND_LIBRARY and _due(e, now) and detail_of(e)
    ]
    due.sort(
        key=lambda e: (
            e["checked_at"] or "",
            _ORDER.get(detail_of(e).get("reason"), 9),
            e["title"],
        )
    )
    hits = []
    for entry in due[:limit]:
        detail = detail_of(entry)
        detail["long_cut"] = bool(_LONGER_CUT_RE.search(Path(entry["path"]).name))
        hit, notes = find(detail)
        values = {"checked_at": upgrades._now()}
        detail["notes"] = notes[:8]
        if hit:
            detail["new"] = {**hit["facts"], "site": hit["site"]}
            new_class = size_class(hit["facts"]["width"], hit["facts"]["height"])
            values.update(
                status="available",
                source_url=hit["url"],
                series_url=hit["url"],
                provider=hit["provider"],
                new_label=f"{new_class}p",
                found_at=upgrades._now(),
                last_error=None,
            )
            hits.append({**entry, **values})
        upgrades._update(
            entry["id"], detail=json.dumps(detail, ensure_ascii=False), **values
        )
    return hits


# ---------------------------------------------------------------------------
# After the download
# ---------------------------------------------------------------------------
def keeps_promise(entry, path):
    """The downloaded file itself, measured: True, False, None = ask later.

    The worker may have fallen back to another hoster with a smaller picture.
    """
    facts = measure_file(path)
    if facts is None:
        return None
    if facts.get("broken"):
        return False
    good, why = better(detail_of(entry), facts)
    if not good:
        logger.info("library upgrades: %s is not better: %s", path, why)
    return good


def move_home(original, new_path, since):
    """Put the new film into the folder the old one lived in; returns its path.

    The library's own folder keeps its name, its artwork and its nfo. What is
    left of the download's folder goes when only artwork written since then is
    in it.
    """
    original, new_path = Path(original), Path(new_path)
    if new_path.parent == original.parent:
        return new_path
    target = original.parent / f"{original.parent.name}{new_path.suffix}"
    if target.exists() or not original.parent.is_dir():
        return new_path
    try:
        os.rename(new_path, target)
    except OSError as exc:
        logger.warning("library upgrades: could not move %s: %s", new_path, exc)
        return new_path
    folder = new_path.parent
    try:
        rest = list(folder.iterdir())
        if all(
            f.is_file()
            and f.suffix.lower() in _LEFTOVER_SUFFIXES
            and f.stat().st_mtime >= since
            for f in rest
        ):
            for file in rest:
                file.unlink()
            folder.rmdir()
    except OSError:
        logger.debug("library upgrades: %s stays", folder)
    return target
