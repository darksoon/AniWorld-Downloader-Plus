"""AutoSync.

On a schedule it pulls aniworld's newest-episodes list and looks for titles you
already have on disk. A hit queues the missing episodes of that series, so a
series you started stays complete without tracking it by hand.

The schedule is either an interval (every 24 hours by default) or fixed times
in cron form ("every monday and friday at 22:00"). See schedule.py.

The release calendars of aniworld.to and s.to add episodes of the last days
that already left that list, see release_calendar.py.

Nothing is tracked explicitly: the library is the whitelist and the exclusion
list is the only opt-out.

By default a hit queues everything the series is missing, so one episode on disk
is enough to pull the rest in. The "only new episodes" setting narrows that to
the episodes the feed actually announced, for people who have gaps on purpose.
"""

import re
import threading
import time
from datetime import UTC, datetime, timedelta

from ..config import LANG_CODE_MAP, LANG_KEY_MAP, LANG_LABELS
from ..logger import get_logger
from ..models.common.numbering import downloaded_episode_owners, episode_is_downloaded
from ..providers import normalize_url, resolve_provider
from ..search import fetch_new_episodes
from . import db, paths, release_calendar, schedule
from .media import BADGE_ORDER, episode_files_in_folder, folder_matches_title
from .settings_store import (
    autosync_backfill,
    autosync_calendar,
    autosync_cron_schedule,
    autosync_enabled,
    autosync_interval_seconds,
    autosync_mode,
    autosync_new_only,
    autosync_schedule_description,
)

logger = get_logger(__name__)

# How long the thread sleeps at most. A run that is due sooner shortens the nap
# so a fixed time is hit on the minute, and waking up regardless keeps a
# schedule changed in the settings from needing a restart.
TICK_SECONDS = 300
MIN_TICK_SECONDS = 5

# How far ahead of now a stored "last run" may be before it is treated as junk
_CLOCK_SLACK = timedelta(minutes=5)

# aniworld tags each row with the flag graphic of its language
FLAG_TO_LABEL = {
    "german": "German Dub",
    "english": "English Dub",
    "japanese-german": "German Sub",
    "japanese-english": "English Sub",
}

_run_lock = threading.Lock()
_started = False
_start_lock = threading.Lock()

# Set the first time the schedule is looked at, see _anchor()
_anchored_at = None


def _now():
    return datetime.now(UTC)


def _local(moment):
    """A UTC instant as naive local wall-clock time, which is what cron means."""
    return moment.astimezone().replace(tzinfo=None)


def _utc(wall_clock):
    """Naive local wall-clock time back to UTC."""
    return wall_clock.astimezone(UTC)


def _parse(value):
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None
    if parsed is not None and parsed.tzinfo is None:
        # Hand-edited, or written by a version that stored it without one.
        # Everything else here is UTC, and comparing the two kinds raises.
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------
def _label_lookup():
    """(audio code, subtitle code) -> language label, inverted from the config maps."""
    lookup = {}
    for key, (audio, subtitles) in LANG_KEY_MAP.items():
        label = LANG_LABELS.get(key)
        if label:
            lookup[(LANG_CODE_MAP[audio], LANG_CODE_MAP[subtitles])] = label
    return lookup


# Tags other tools write for the same language (ISO 639-2/B and -1 codes)
_LANG_ALIASES = {"ger": "deu", "de": "deu", "en": "eng", "ja": "jpn", "jap": "jpn"}


def _canonical_langs(codes):
    return {
        _LANG_ALIASES.get(str(code).lower(), str(code).lower()) for code in codes or ()
    }


def languages_from_probe(episode_path):
    """Language labels a downloaded file actually contains.

    Subtitles are burned into the video stream and the video track carries the
    subtitle language tag, which is the same thing the downloader compares
    against when deciding whether an episode still needs work.
    """
    from ..models.common.common import check_downloaded

    try:
        probe = check_downloaded(episode_path)
    except Exception as exc:
        logger.debug("AutoSync: probe failed for %s: %s", episode_path, exc)
        return set()
    if not probe.get("exists"):
        return set()

    audio_langs = _canonical_langs(probe.get("audio_langs"))
    video_langs = _canonical_langs(probe.get("video_langs"))

    found = set()
    for (audio_code, sub_code), label in _label_lookup().items():
        if audio_code not in audio_langs:
            continue
        # A dub has no burned-in subtitles, any video track will do
        if sub_code is None or sub_code in video_langs:
            found.add(label)
    return found


def _first_video_file(folder):
    from .library import VIDEO_EXTENSIONS

    try:
        for file in sorted(folder.rglob("*")):
            if file.is_file() and file.suffix.lower() in VIDEO_EXTENSIONS:
                return file
    except OSError:
        pass
    return None


def detect_languages(folder, lang_folder=None):
    """Languages a title on disk is held in.

    With language separation on the folder name already says it, otherwise the
    file itself is probed. An empty set means we could not tell.
    """
    if lang_folder:
        for label, name in paths.LANG_FOLDERS.items():
            if name == lang_folder:
                return {label}

    # Several files, not just the first: a folder may mix a dub and
    # a subbed release. The languages most of them carry win, on a tie the
    # newest download decides (what you collect now).
    samples = _sample_video_files(folder)
    if not samples:
        sample = _first_video_file(folder)
        return languages_from_probe(sample) if sample else set()
    found = [labels for labels in map(_cached_languages, samples) if labels]
    if not found:
        return set()
    counts = {}
    for labels in found:
        for label in labels:
            counts[label] = counts.get(label, 0) + 1
    majority = {label for label, n in counts.items() if n * 2 > len(found)}
    return majority or found[-1]


_SAMPLE_PER_FOLDER = 6
_EXTRA_FOLDERS = {
    "extras",
    "extra",
    "trailers",
    "trailer",
    "featurettes",
    "behind the scenes",
    "deleted scenes",
    "interviews",
    "shorts",
    "other",
    "specials",
    "season 00",
    "season 0",
}
_language_cache = {}  # (path, size, mtime) -> labels; files rarely change


def _sample_video_files(folder):
    """One episode file per season folder plus the newest, oldest first.

    Extras and trailers never vote: they are often in another language.
    """
    from .library import VIDEO_EXTENSIONS
    from .media import EPISODE_RE

    stamped = []
    try:
        for file in folder.rglob("*"):
            if file.suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            if not EPISODE_RE.search(file.name):
                continue
            if any(
                part.lower() in _EXTRA_FOLDERS
                for part in file.relative_to(folder).parts[:-1]
            ):
                continue
            try:
                if not file.is_file():
                    continue
                stamped.append((file.stat().st_mtime, file))
            except OSError:
                continue
    except OSError:
        return []
    if not stamped:
        return []
    picked = {}
    for _mtime, file in sorted(stamped, key=lambda item: str(item[1])):
        picked.setdefault(file.parent, file)
    newest = max(stamped)[1]
    sample = [f for f in picked.values() if f != newest][: _SAMPLE_PER_FOLDER - 1]
    return [*sample, newest]  # the newest last: it breaks a tie


def _cached_languages(path):
    try:
        info = path.stat()
    except OSError:
        return set()
    key = (str(path), info.st_size, info.st_mtime)
    labels = _language_cache.get(key)
    if labels is None:
        labels = frozenset(languages_from_probe(path))
        if labels:  # an empty probe may be a passing storage hiccup
            if len(_language_cache) > 20000:
                _language_cache.clear()
            _language_cache[key] = labels
    return set(labels)


def _preferred(labels):
    """Pick one label when a title is held in several languages."""
    order = {label: index for index, label in enumerate(BADGE_ORDER)}
    return min(labels, key=lambda label: order.get(label, len(order)))


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------
def _library_folders():
    """Every title folder on disk with the root and language folder it sits in."""
    separated = paths.lang_separation_enabled()
    entries = []

    for root_name, path_id, root in paths.download_roots():
        bases = (
            [(root / name, name) for name in paths.ALL_LANG_FOLDERS]
            if separated
            else [(root, None)]
        )
        for base, lang_folder in bases:
            if not base.is_dir():
                continue
            try:
                children = list(base.iterdir())
            except OSError:
                continue
            for folder in children:
                if folder.is_dir() and not folder.name.startswith("."):
                    entries.append((folder, path_id, lang_folder, root_name))
    return entries


def _where(candidate):
    """Human label for one copy, so a report row says which one it is about."""
    parts = [candidate["root_name"]]
    if candidate["lang_folder"]:
        parts.append(candidate["lang_folder"])
    return " / ".join(parts)


def _series_url(episode_url):
    """Strip an episode URL back to its series page."""
    return re.split(r"/(?:staffel-\d+|filme)(?:/|$)", episode_url, maxsplit=1)[0]


_EPISODE_NUMBERS = re.compile(r"/(?:staffel-(\d+)/episode|filme/film)-(\d+)")


def _numbers(episode_url):
    """(season, episode) read straight off the URL, or None if it has neither.

    Movies are season 0, matching their S00Exx files.
    """
    match = _EPISODE_NUMBERS.search(episode_url)
    return (int(match.group(1) or 0), int(match.group(2))) if match else None


def find_candidates():
    """One candidate per copy of a series that the feed has new episodes for.

    Matching is done on folder names rather than by rendering the naming
    template, so it keeps working after the template changes.

    The same show can sit on disk more than once: twice in different languages,
    or in two libraries. Every copy is its own download with its own language,
    so every copy gets its own candidate rather than the first match standing in
    for all of them.
    """
    episodes = fetch_new_episodes()
    if episodes is None:
        raise RuntimeError("Could not fetch the newest episodes from aniworld.to")

    folders = _library_folders()
    excluded = db.excluded_series_urls()

    # A series shows up once per new episode. Collapse the feed first, keeping
    # every URL so the "only new episodes" mode has the full set, and merging
    # the flags since the episodes are not always out in the same languages.
    announced = {}
    for entry in episodes:
        title = (entry.get("title") or "").strip()
        if not title:
            continue
        series_url = _series_url(entry["url"])
        if db._excl_norm(series_url) in excluded:
            continue

        labels = {
            FLAG_TO_LABEL[flag]
            for flag in entry.get("languages", [])
            if flag in FLAG_TO_LABEL
        }
        seen = announced.get(series_url)
        if seen:
            seen["new_episodes_with_langs"][entry["url"]] = set(labels)
            seen["new_languages"] |= labels
        else:
            announced[series_url] = {
                "title": title,
                "series_url": series_url,
                "new_languages": set(labels),
                "new_episodes_with_langs": {entry["url"]: set(labels)},
            }

    manual = db.all_folder_matches()
    candidates = []
    for record in announced.values():
        for folder, path_id, lang_folder, root_name in folders:
            tied = manual.get(folder.name, {}).get("series_url")
            if tied:
                # Tied by hand to a series: only that series, whatever the name says
                if normalize_url(tied) != normalize_url(record["series_url"]):
                    continue
            elif not folder_matches_title(folder.name, record["title"]):
                continue
            candidates.append(
                {
                    **record,
                    "folder": folder,
                    "custom_path_id": path_id,
                    "lang_folder": lang_folder,
                    "root_name": root_name,
                }
            )
    if autosync_calendar():
        try:
            candidates += [
                record
                for record in release_calendar.missed_releases(
                    {candidate["series_url"] for candidate in candidates}
                )
                if db._excl_norm(record["series_url"]) not in excluded
            ]
        except Exception as exc:  # the list above still counts
            logger.warning("AutoSync: could not use the calendar: %s", exc)
    return _one_copy_per_place(candidates)


def _one_copy_per_place(candidates):
    """Keep one folder per series, library and language.

    Two folders for the same show side by side ("Show" and a media manager's
    "Show (2025) [imdbid-…]") are one copy split in two, not two copies. Filling
    in the near-empty one re-downloads the whole series, so only the folder
    with the most episodes is synced; the other is left alone. A dub and a sub
    of the same show stay two copies. A folder whose language cannot be told
    (no video in it yet) counts as a split of whichever copy sits next to it.
    """
    groups = {}
    for candidate in candidates:
        base = (
            normalize_url(candidate["series_url"]),
            candidate["custom_path_id"],
            candidate["lang_folder"],
        )
        try:
            count = len(episodes_in_folder(candidate["folder"]))
        except OSError:
            count = 0
        try:
            languages = frozenset(
                detect_languages(candidate["folder"], candidate["lang_folder"])
            )
        except Exception:
            languages = frozenset()
        groups.setdefault(base, []).append((count, languages, candidate))

    kept_ids = set()
    for members in groups.values():
        if len(members) == 1:
            kept_ids.add(id(members[0][2]))
            continue
        known = [m for m in members if m[1]]
        clusters = {}
        for member in known or members:
            clusters.setdefault(member[1], []).append(member)
        for cluster in clusters.values():
            best = max(cluster, key=lambda m: m[0])
            kept_ids.add(id(best[2]))
        for count, _languages, candidate in members:
            if id(candidate) not in kept_ids:
                logger.info(
                    "AutoSync: %s splits a copy of %s, syncing the fuller folder",
                    candidate["folder"].name,
                    candidate["title"],
                )
    return [c for c in candidates if id(c) in kept_ids]


# ---------------------------------------------------------------------------
# Running a cycle
# ---------------------------------------------------------------------------
def _default_provider():
    from ..config import get_provider_fallback_order
    from .media import WORKING_PROVIDERS

    order = list(get_provider_fallback_order(WORKING_PROVIDERS))
    return order[0] if order else "VOE"


def episodes_in_folder(folder):
    """(season, episode) numbers sitting in this one copy.

    media.downloaded_episodes() unions every root and language folder, which is
    right for the "already downloaded" badge but wrong here: a German copy would
    look complete because the English copy next to it has the episode, and would
    then never be filled in.
    """
    return set(episode_files_in_folder(folder))


def _missing_episodes(
    series, have, *, ambiguous_urls=None, skip_extras=False, language=None
):
    """Episode URLs of a series that are not in this copy yet.

    ``skip_extras`` leaves out the movie collection and season 0: filling old
    gaps should not drop films into a series folder (they belong with the
    movies) nor specials a library numbers its own way.

    ``language`` leaves out episodes the season listing shows as not out in
    that language yet (a dub lagging behind, or not aired at all). They would
    only fail in the queue; AutoSync picks them up once they are released.
    """
    from .completeness import _episode_languages

    listings = []
    for season in series.seasons:
        if skip_extras and (
            getattr(season, "are_movies", False)
            or getattr(season, "season_number", None) == 0
        ):
            continue
        episodes = season.episodes
        languages = _episode_languages(season, episodes) if language else {}
        listings.append((episodes, languages))
    # s.to lists an announced episode without any badge. Where the series shows
    # badges at all, an episode without one is not out yet (as in _coverage).
    has_badges = any(languages for _episodes, languages in listings)

    missing = []
    for episodes, languages in listings:
        ambiguous = set()
        downloaded_urls = set(
            downloaded_episode_owners(
                episodes, have, strict=False, ambiguous_urls=ambiguous
            ).values()
        )
        for episode in episodes:
            if episode.url in downloaded_urls:
                continue
            if has_badges and language not in languages.get(episode.url, ()):
                continue
            if episode.url not in ambiguous:
                missing.append(episode.url)
            elif ambiguous_urls is not None:
                ambiguous_urls.add(episode.url)
    # Never queue what the user ignored in the completeness check
    from . import ignored_episodes

    return ignored_episodes.split(missing)[0]


def _announced_episodes(episode_urls, have, *, ambiguous_urls=None):
    """Only the episodes the feed announced, minus whatever this copy has.

    Resolve only the announced episodes, including their English title markers;
    the URL alone always contains the seasonal index.
    """
    missing = []
    seasons = {}
    for url in episode_urls:
        if _numbers(url) is None:
            continue
        provider = resolve_provider(url)
        season_url = url.rsplit("/", 1)[0]
        if season_url not in seasons:
            seasons[season_url] = provider.season_cls(url=season_url)
        season = seasons[season_url]
        episode = next((entry for entry in season.episodes if entry.url == url), None)
        if episode is None:
            episode = provider.episode_cls(url=url, season=season)
        ambiguous = set()
        if episode_is_downloaded(episode, have, ambiguous_urls=ambiguous):
            continue
        if url not in ambiguous:
            missing.append(url)
        elif ambiguous_urls is not None:
            ambiguous_urls.add(url)
    from . import ignored_episodes

    return ignored_episodes.split(missing)[0]


def _handle(candidate, provider_name, dry=False):
    """Resolve one copy into a queue entry. Returns a report row.

    Reasons are shown verbatim on the Auto-Sync page, so they read as sentences.
    """
    title = candidate["title"]
    series_url = normalize_url(candidate["series_url"])
    report = {"title": title, "series_url": series_url, "where": _where(candidate)}

    if candidate.get("force_language"):
        have_languages = {candidate["force_language"]}
    else:
        have_languages = detect_languages(candidate["folder"], candidate["lang_folder"])
    if not have_languages and candidate.get("manual"):
        # Pressed by hand on one series: the configured language is a safe
        # guess there (the check counts with it too), unlike a whole AutoSync run
        from .settings_store import default_language

        have_languages = {default_language()}
    if not have_languages:
        # Guessing here could pull a whole series in a language you never watch
        return {
            **report,
            "status": "skipped",
            "reason": "Could not detect the language of the existing files.",
        }

    usable = have_languages & candidate["new_languages"]
    if not usable:
        return {
            **report,
            "status": "skipped",
            "reason": "This copy is in {have}, and the new episode is only out in {new}.".format(
                have=", ".join(sorted(have_languages)),
                new=", ".join(sorted(candidate["new_languages"])) or "another language",
            ),
        }

    language = _preferred(usable)

    # Per copy, not per series: the same show queued for another language or
    # another library is a different download and must not block this one.
    if candidate.get("only_episodes") is None and db.is_copy_queued_or_running(
        series_url, language, candidate["custom_path_id"]
    ):
        return {
            **report,
            "status": "skipped",
            "language": language,
            "reason": "This copy is already in the queue.",
        }

    try:
        have = episode_files_in_folder(candidate["folder"], strict=True)
    except OSError as exc:
        logger.warning("AutoSync: could not read %s: %s", candidate["folder"], exc)
        return {
            **report,
            "status": "skipped",
            "language": language,
            "reason": "A part of this folder could not be read.",
        }
    if candidate.get("backfill"):
        # Same budget as the completeness check: the site blocks bursts
        from .completeness import _pace

        _pace()
    series = resolve_provider(series_url).series_cls(url=series_url)
    ambiguous = set()
    if candidate.get("backfill"):
        missing = _missing_episodes(
            series,
            have,
            ambiguous_urls=ambiguous,
            # Films and specials only when asked for by hand, never by AutoSync
            skip_extras=not candidate.get("manual"),
            language=language,
        )
        only = candidate.get("only_episodes")
        if only is not None:
            missing = [url for url in missing if normalize_url(url) in only]
    elif candidate.get("announced_only") or autosync_new_only():
        valid_urls = [
            url
            for url, langs in candidate.get("new_episodes_with_langs", {}).items()
            if language in langs
        ]
        missing = _announced_episodes(valid_urls, have, ambiguous_urls=ambiguous)
    else:
        missing = _missing_episodes(
            series,
            have,
            ambiguous_urls=ambiguous,
            # Films and specials only when asked for by hand, never by AutoSync
            skip_extras=not candidate.get("manual"),
            language=language,
        )
        # Filter out episodes that are in the feed but lack the required language
        feed_episodes = candidate.get("new_episodes_with_langs", {})
        missing = [
            url
            for url in missing
            if url not in feed_episodes or language in feed_episodes[url]
        ]

    # An episode another library holds is not loaded here a second time (#19)
    if missing and not candidate.get("manual"):
        from .completeness import elsewhere_urls

        try:
            elsewhere = elsewhere_urls(candidate["folder"].name, _where(candidate))
        except Exception:  # best-effort, the report may not exist yet
            elsewhere = set()
        if elsewhere:
            missing = [url for url in missing if url not in elsewhere]

    # A parked or queued episode of this copy is never queued twice
    busy = db.active_episode_urls(series_url, language, candidate["custom_path_id"])
    # nor one whose file is moved aside while its dub downloads (another
    # language, so the line above does not see it)
    try:
        from . import upgrades

        if candidate.get("source") != "upgrade":  # the swap's own download passes
            busy = set(busy) | upgrades.swapping_urls()
    except Exception:  # pragma: no cover - best-effort
        logger.debug("AutoSync: could not read the upgrade swaps")
    if busy:
        missing = [url for url in missing if normalize_url(url) not in busy]

    # An episode that keeps failing (every hoster down) waits a few hours
    # instead of failing again every run. A click by hand always tries.
    paused = {}
    if missing and not candidate.get("manual"):
        from . import history

        paused = history.failure_pauses(missing)
        missing = [url for url in missing if url not in paused]

    # Files under numbers the site does not have: the library is sorted
    # differently, so what looks missing may well be on disk already. Loading
    # it would only make duplicates; a click by hand still loads.
    if missing and not candidate.get("manual"):
        from .completeness import series_orphans

        try:
            orphans = series_orphans(series, have)
        except Exception as exc:  # a probe must not stop the run
            logger.debug("autosync: orphan check failed for %s: %s", series_url, exc)
            orphans = []
        if orphans:
            first = ", ".join(f"S{s:02d}E{e:02d}" for s, e in orphans[:3])
            return {
                **report,
                "status": "skipped",
                "language": language,
                "reason": (
                    f"{len(orphans)} file(s) in this folder use episode numbers the "
                    f"site does not list ({first}). The numbering differs, so "
                    "nothing is loaded automatically. Check the series page."
                ),
            }

    if ambiguous:
        report["reason"] = (
            f"Skipped {len(ambiguous)} episode(s) with ambiguous filenames in this folder."
        )
    elif paused and not missing:
        until = _local(max(paused.values()).replace(tzinfo=UTC))
        report["reason"] = (
            f"{len(paused)} episode(s) failed on every hoster, next try after "
            f"{until:%H:%M}."
        )
    if not missing:
        status = "skipped" if ambiguous or paused else "up-to-date"
        return {**report, "status": status, "language": language}

    if dry:
        # The preview lists what a real run would queue
        from .history import episode_label

        return {
            **report,
            "title": series.title or title,
            "status": "would-queue",
            "language": language,
            "episodes": len(missing),
            "labels": [episode_label(url) for url in missing[:40]],
        }

    if candidate.get("announced_only") or candidate.get("backfill"):
        _keep_in_folder(candidate["folder"], series_url, series.title or title)

    if candidate.get("source") == "repair":
        queue_id = db.add_repair_to_queue(
            series.title or title,
            series_url,
            missing,
            language,
            provider_name,
            candidate["custom_path_id"],
        )
    else:
        queue_id = db.add_to_queue(
            title=series.title or title,
            series_url=series_url,
            episodes=missing,
            language=language,
            provider=provider_name,
            custom_path_id=candidate["custom_path_id"],
            # a button press is not AutoSync, the queue tells them apart
            source=(
                candidate["source"]
                if candidate.get("source") == "upgrade"
                else "manual"
                if candidate.get("manual")
                else "autosync"
            ),
        )
    return {
        **report,
        "status": "queued",
        "language": language,
        "episodes": len(missing),
        "queue_id": queue_id,
    }


def _folder_series_url(folder_name, path_id=None):
    """The series a library folder belongs to: set by hand, else the check's match.

    The check caches its matches per site, so the library's sites decide which
    entry belongs to this folder.
    """
    from .completeness import _cache_key, sites_for_path

    manual = db.get_folder_match(folder_name)
    if manual:
        return manual["series_url"], manual["title"]
    for site in sites_for_path(path_id):
        cached = db.completeness_cached_match(_cache_key(folder_name, site))
        if cached:
            return cached["series_url"], cached["matched_title"]
    return None, None


def _backfill_candidate(folder, path_id, lang_folder, root_name, series_url, title):
    return {
        "title": title or folder.name,
        "series_url": series_url,
        # Any language the copy already has will do for older episodes
        "new_languages": set(FLAG_TO_LABEL.values()),
        "new_episodes_with_langs": {},
        "backfill": True,
        "folder": folder,
        "custom_path_id": path_id,
        "lang_folder": lang_folder,
        "root_name": root_name,
    }


# Old gaps are filled a few series at a time, and a copy that was just tried is
# left alone for a while: if its episodes keep failing it would otherwise be
# queued again on every cycle.
BACKFILL_MAX_SERIES = 3
BACKFILL_RETRY_DAYS = 7


def _writes_into(folder, series_url, title):
    """True when a download of this series would land in ``folder``.

    The check's own match may be loose ("Bunny Girl Senpai" for "Rascal Does
    Not Dream of Bunny Girl Senpai"). Nobody looks at what is filled on its
    own, so that takes a folder tied by hand or one whose name matches.
    """
    manual = db.get_folder_match(folder.name)
    if manual:
        return normalize_url(manual["series_url"]) == series_url
    from ..models.common.titles import existing_series_folder

    return existing_series_folder(folder.parent, title or "", known=False) == folder


def _keep_in_folder(folder, series_url, title):
    """Tie the folder whose gap is being filled, so the episode lands in it.

    Without the setting to reuse folders the downloader would otherwise start
    a second one, named by the template, and the gap here would stay open.
    """
    from ..models.common.titles import reuse_existing_folder_enabled

    if reuse_existing_folder_enabled() or db.get_folder_match(folder.name):
        return
    if _writes_into(folder, series_url, title):
        db.set_folder_match(folder.name, series_url, title or "")


def backfill_candidates(skip_folders=(), limit=BACKFILL_MAX_SERIES):
    """Copies with gaps the completeness check found, minus switched-off series."""
    gaps = {normalize_url(url) for url in db.completeness_series_with_gaps()}
    excluded = {normalize_url(url) for url in db.excluded_series_urls()}
    skip = set(skip_folders)
    # Only folders the check looked at: its gaps are about those, and a film
    # library holding a folder of the same name must not get episodes.
    from .completeness import _title_folders

    try:
        checked = {item[0] for item in _title_folders()}
    except Exception:  # pragma: no cover - disk read guard
        checked = set()
    candidates = []
    for folder, path_id, lang_folder, root_name in _library_folders():
        if len(candidates) >= limit:
            break
        if folder in skip or folder not in checked:
            continue
        series_url, title = _folder_series_url(folder.name, path_id)
        if not series_url:
            continue
        series_url = normalize_url(series_url)
        if series_url not in gaps or series_url in excluded:
            continue
        if db.backfill_attempted_recently(series_url, str(folder), BACKFILL_RETRY_DAYS):
            continue
        if not _writes_into(folder, series_url, title):
            continue
        candidates.append(
            _backfill_candidate(
                folder, path_id, lang_folder, root_name, series_url, title
            )
        )
    return candidates


def queue_in_language(folder_name, where, episodes, language):
    """Queue picked episodes in a language other than the folder's own.

    For "dub pending" episodes the user wants now anyway (say German Sub in a
    German Dub folder). The download lands in the same folder; AutoSync keeps
    waiting for the folder's own language as before.
    """
    if language not in FLAG_TO_LABEL.values():
        raise ValueError("Unknown language")
    for folder, path_id, lang_folder, root_name in _library_folders():
        if folder.name != folder_name:
            continue
        if (
            where is not None
            and _where({"root_name": root_name, "lang_folder": lang_folder}) != where
        ):
            continue
        series_url, title = _folder_series_url(folder_name, path_id)
        if not series_url:
            raise LookupError("This folder is not matched to a series yet")
        if not db.get_folder_match(folder_name):
            db.set_folder_match(folder_name, normalize_url(series_url), title or "")
        wanted = []
        busy = db.active_episode_urls(series_url, language, path_id)
        for url in episodes:
            url = normalize_url(url)
            if url not in busy and url not in wanted:
                wanted.append(url)
        if not wanted:
            return {"status": "up-to-date", "language": language, "episodes": 0}
        queue_id = db.add_to_queue(
            title=title or folder_name,
            series_url=series_url,
            episodes=wanted,
            language=language,
            provider=_default_provider(),
            custom_path_id=path_id,
            source="autosync",
        )
        from . import worker

        worker.ensure_started()
        return {
            "status": "queued",
            "language": language,
            "episodes": len(wanted),
            "queue_id": queue_id,
        }
    raise LookupError("No such folder in the library")


def queue_missing(folder_name, where=None, episodes=None, source=None, language=None):
    """Queue the missing episodes of one library folder (the library's button).

    ``episodes`` limits it to those episode URLs (picked one by one in the
    check); without it every missing episode is queued. ``language`` loads them
    in that language instead of the folder's (a dub replacing subtitled files).

    Returns the report row _handle produced. Raises LookupError when the folder
    is unknown or not tied to a series yet.
    """
    for folder, path_id, lang_folder, root_name in _library_folders():
        if folder.name != folder_name:
            continue
        candidate = {"root_name": root_name, "lang_folder": lang_folder}
        if where is not None and _where(candidate) != where:
            continue
        series_url, title = _folder_series_url(folder_name, path_id)
        if not series_url:
            raise LookupError("This folder is not matched to a series yet")
        if not db.get_folder_match(folder_name):
            # Pressing the button confirms the check's match. Tie the folder
            # to it so the download lands here, not in a new folder.
            db.set_folder_match(folder_name, normalize_url(series_url), title or "")
        candidate = _backfill_candidate(
            folder, path_id, lang_folder, root_name, series_url, title
        )
        candidate["manual"] = True
        if source:
            candidate["source"] = source
        if language:
            candidate["force_language"] = language
        if episodes is not None:
            candidate["only_episodes"] = {normalize_url(url) for url in episodes}
        row = _handle(candidate, _default_provider())
        if row.get("status") == "queued":
            from . import worker

            worker.ensure_started()
        return row
    raise LookupError("No such folder in the library")


def run_cycle():
    """One full pass. Returns a report dict, also stored for the AutoSync page."""
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError("A sync is already running")

    started = _now()
    try:
        provider_name = _default_provider()
        rows = []
        try:
            candidates = find_candidates()
        except Exception as exc:
            logger.error("AutoSync: %s", exc)
            report = {
                "started_at": started.isoformat(),
                "error": str(exc),
                "checked": 0,
                "queued": 0,
                "results": [],
            }
            db.set_autosync_state(
                last_run=started.isoformat(), last_report=_dump(report)
            )
            return report

        if autosync_backfill():
            try:
                candidates += backfill_candidates(
                    skip_folders={c["folder"] for c in candidates}
                )
            except Exception as exc:
                logger.error("AutoSync: could not collect gaps: %s", exc)

        for candidate in candidates:
            if candidate.get("backfill"):
                db.mark_backfill_attempt(
                    candidate["series_url"], str(candidate["folder"])
                )
            try:
                rows.append(_handle(candidate, provider_name))
                if candidate.get("backfill") and rows[-1]["status"] == "skipped":
                    # Nothing was tried (failed lately, still queued, a slow
                    # disk): that is worth another look tomorrow, not in a week
                    db.mark_backfill_attempt(
                        candidate["series_url"],
                        str(candidate["folder"]),
                        days_ago=BACKFILL_RETRY_DAYS - 1,
                    )
            except Exception as exc:
                logger.error("AutoSync failed for %s: %s", candidate["title"], exc)
                rows.append(
                    {
                        "title": candidate["title"],
                        "series_url": candidate["series_url"],
                        "where": _where(candidate),
                        "status": "error",
                        "reason": str(exc)[:200],
                    }
                )

        report = {
            "started_at": started.isoformat(),
            "finished_at": _now().isoformat(),
            "checked": len(candidates),
            "queued": sum(1 for row in rows if row["status"] == "queued"),
            "results": rows,
        }
        db.set_autosync_state(last_run=started.isoformat(), last_report=_dump(report))
        logger.info(
            "AutoSync finished: %d matched, %d queued",
            report["checked"],
            report["queued"],
        )

        if report["queued"]:
            from . import worker

            worker.ensure_started()
        return report
    finally:
        _run_lock.release()


def preview():
    """What the next run would queue, without queueing anything.

    Same candidates and the same per-copy decisions as ``run_cycle``, but no
    queue entries and no backfill bookkeeping, so it can run any time.
    """
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError("A sync is already running")
    started = _now()
    try:
        provider_name = _default_provider()
        candidates = find_candidates()
        if autosync_backfill():
            try:
                candidates += backfill_candidates(
                    skip_folders={c["folder"] for c in candidates}
                )
            except Exception as exc:
                logger.error("AutoSync preview: could not collect gaps: %s", exc)
        rows = []
        for candidate in candidates:
            try:
                rows.append(_handle(candidate, provider_name, dry=True))
            except Exception as exc:
                rows.append(
                    {
                        "title": candidate["title"],
                        "series_url": candidate["series_url"],
                        "where": _where(candidate),
                        "status": "error",
                        "reason": str(exc)[:200],
                    }
                )
        upcoming = next_run_at()
        return {
            "started_at": started.isoformat(),
            "finished_at": _now().isoformat(),
            "checked": len(candidates),
            "would_queue": sum(1 for r in rows if r["status"] == "would-queue"),
            "episodes": sum(
                r.get("episodes", 0) for r in rows if r["status"] == "would-queue"
            ),
            "next_run": upcoming.isoformat() if upcoming else None,
            "results": rows,
        }
    finally:
        _run_lock.release()


def _dump(report):
    import json

    return json.dumps(report)


def is_running():
    return _run_lock.locked()


def status():
    """What the AutoSync page shows."""
    import json

    state = db.get_autosync_state()
    last_run = _parse(state.get("last_run"))
    report = None
    if state.get("last_report"):
        try:
            report = json.loads(state["last_report"])
        except ValueError:
            report = None

    fixed = _fixed_times()
    interval_seconds = autosync_interval_seconds()
    upcoming = next_run_at()

    return {
        "enabled": autosync_enabled(),
        "new_only": autosync_new_only(),
        "running": _run_lock.locked(),
        "mode": autosync_mode(),
        "interval": schedule.format_interval(interval_seconds),
        "interval_seconds": interval_seconds,
        # Kept for anything that read the status before the schedule was
        # settable, when it was always 24. Whole hours no longer cover it.
        "interval_hours": round(interval_seconds / 3600, 4),
        "cron": fixed.expression if fixed else None,
        "schedule": autosync_schedule_description(),
        "last_run": last_run.isoformat() if last_run else None,
        "next_run": upcoming.isoformat() if upcoming else None,
        "last_report": report,
    }


# ---------------------------------------------------------------------------
# The worker
# ---------------------------------------------------------------------------
def _fixed_times():
    """The parsed fixed times, or None for interval mode and a broken schedule."""
    try:
        return autosync_cron_schedule()
    except schedule.ScheduleError as exc:
        # settings_store already falls back to the default, so this is only
        # reachable if that default itself stopped parsing.
        logger.error(
            "AutoSync: unusable schedule, falling back to the interval: %s", exc
        )
        return None


def _anchor():
    """Stands in for "last run" while Auto-Sync has never run.

    Fixed times are counted from the moment Auto-Sync was switched on, so
    turning it on at 23:00 with "every day at 22:00" waits for tomorrow
    instead of queueing a pile of downloads on the spot.
    """
    global _anchored_at
    if _anchored_at is None:
        _anchored_at = _now()
    return _anchored_at


def _reset_anchor():
    """While Auto-Sync is off there is nothing to count from, so the anchor
    follows the clock and freezes at the moment it is switched on."""
    global _anchored_at
    _anchored_at = _now()


def next_run_at():
    """When the next cycle is due, in UTC, or None if the schedule never fires."""
    last_run = _parse(db.get_autosync_state().get("last_run"))
    fixed = _fixed_times()

    if last_run is not None and last_run - _now() > _CLOCK_SLACK:
        # Written while the clock was wrong, a dead CMOS battery say. Counting
        # from it would park the next run in that future and never run again,
        # so ignore it: the next cycle writes a sane one and it heals itself.
        logger.warning(
            "AutoSync: the last run is in the future (%s), ignoring it", last_run
        )
        last_run = None

    if fixed is None:
        # An interval install that has never run is due right away, which is
        # what Auto-Sync did before the schedule was configurable.
        if last_run is None:
            return _anchor()
        return last_run + timedelta(seconds=autosync_interval_seconds())

    since = last_run or _anchor()
    upcoming = fixed.next_run(_local(since))
    # In the hour the clocks go back, a wall-clock time after the last run can
    # lie before it: such a run would be due again and again
    while upcoming and _utc(upcoming) <= since:
        upcoming = fixed.next_run(upcoming)
    return _utc(upcoming) if upcoming else None


def _due():
    upcoming = next_run_at()
    return upcoming is not None and _now() >= upcoming


def _nap_seconds():
    """How long to sleep: long enough to stay cheap, short enough to be on time."""
    if not autosync_enabled():
        return TICK_SECONDS
    try:
        upcoming = next_run_at()
    except Exception:
        logger.exception("AutoSync: could not work out the next run")
        return TICK_SECONDS
    if upcoming is None:
        return TICK_SECONDS
    seconds = (upcoming - _now()).total_seconds()
    return max(MIN_TICK_SECONDS, min(TICK_SECONDS, seconds))


def _loop():
    while True:
        try:
            # Re-read the settings every tick so a change takes effect
            if autosync_enabled():
                # A manual sync holds the lock; still due on the next tick
                if _due() and not _run_lock.locked():
                    run_cycle()
            else:
                _reset_anchor()
        except Exception:
            logger.exception("AutoSync worker error")
        time.sleep(_nap_seconds())


def ensure_started():
    """Start the scheduling thread once per process."""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    _anchor()
    threading.Thread(target=_loop, name="aniworld-autosync", daemon=True).start()
