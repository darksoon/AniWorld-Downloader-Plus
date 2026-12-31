"""Background download worker.

One global thread processes the queue a single item at a time, so downloads
never fight over ffmpeg or the captcha browser.
"""

import json
import threading
import time

from ..logger import get_logger
from ..providers import normalize_url, resolve_provider
from . import (
    auto_retry,
    captcha_push,
    db,
    disk_guard,
    error_explain,
    history,
    mirror,
    paths,
    portions,
    queue_pause,
    webhook,
)
from .media import mangafire_format

logger = get_logger(__name__)

# Pause before the second try of failed episodes in a queue item (seconds)
_RETRY_PAUSE = 30

_started = False
_start_lock = threading.Lock()

# How long to wait before looking at the queue again when it is empty.
IDLE_SECONDS = 3
# How often open file repairs are looked at while the queue is idle
SETTLE_SECONDS = 60


def is_alive():
    """Health check: is the queue thread still running?"""
    return any(
        t.name == "aniworld-queue" and t.is_alive() for t in threading.enumerate()
    )


def ensure_started():
    """Start the worker thread once per process."""
    global _started
    with _start_lock:
        if _started:
            return
        # only marked started once it worked: a failing database at startup
        # must not leave the process without a worker for good
        db.reset_stale_running()
        threading.Thread(target=_run, name="aniworld-queue", daemon=True).start()
        _started = True


def _free_stuck():
    """Take back an item that still counts as running between two items.

    Only the worker runs items, so the end of that one could not be written
    down (disk full, database locked). Nothing else would ever start again.
    """
    stuck = db.get_running()
    if not stuck:
        return
    logger.warning("Queue item %s was left running", stuck["id"])
    if stuck.get("cancel_requested"):
        db.set_queue_status(stuck["id"], "cancelled")
    else:
        db.reset_stale_running()  # what is on disk already is skipped


def _wait_for_room(queue_id, path):
    """Hold the queue while the target disk is full, until there is room.

    Failing instead would work through the whole queue, and every item would
    have to be started again by hand. Returns the text when the target is not
    there at all, or None. A cancel ends the wait.
    """
    waiting = False
    try:
        while True:
            problem = disk_guard.check(path)
            if not disk_guard.is_full(problem):
                if waiting:
                    logger.info("There is room again, the queue goes on")
                return problem
            if not waiting:
                waiting = True
                logger.warning("The queue waits for free space: %s", problem)
                queue_pause.set_disk_full(True)
            look_again = time.monotonic() + _DISK_POLL
            while time.monotonic() < look_again:
                if db.cancel_flags(queue_id)[0]:
                    return None
                time.sleep(1)
    finally:
        if waiting:
            queue_pause.set_disk_full(False)


def _claim_next():
    """Take the next queued item and mark it running, or None if busy/empty."""
    if db.get_running():
        return None
    item = db.get_next_queued()
    if not item:
        return None
    try:
        db.set_queue_status(item["id"], "running")
    except Exception:
        logger.exception("Could not mark queue item %s as running", item["id"])
        return None
    return item


_PAUSE_POLL = 2  # seconds between looks at the pause state
_DISK_POLL = 15  # seconds between looks at a full disk
_CAPTCHA_STREAK = 2  # unsolved captchas in a row before the rest is parked
_CAPTCHA_MARKS = (
    "player verification timed out",
    "sign-in timed out",
)


_NO_VIDEO_STREAK = 3  # pages without a player in a row before the item ends


def _site_has_no_video(errors):
    """The site shows a page of its own instead of the player."""
    return error_explain.classify(" ".join(errors)) == "site_no_video"


def _throttled(errors):
    return queue_pause.is_throttle_error(" ".join(errors))


def _site_in_trouble(errors):
    return _site_has_no_video(errors) or _throttled(errors)


def _captcha_unsolved(error):
    """A captcha was shown and nobody solved it before the time ran out."""
    low = str(error or "").lower()
    return any(mark in low for mark in _CAPTCHA_MARKS)


# The item the worker is inside right now, also after a force cancel
current_item_id = None


def _run():
    global current_item_id
    _settle_repairs()  # a crash may have left a file moved aside
    last_settle = time.monotonic()
    last_retry = time.monotonic()
    finished = 0
    while True:
        item = None
        status = None
        try:
            _free_stuck()
            if time.monotonic() - last_retry >= auto_retry.INTERVAL:
                last_retry = time.monotonic()
                auto_retry.run()
            # Paused by hand, by the time window or after throttling
            item = None if queue_pause.blocked() else _claim_next() or portions.claim()
            if not item:
                finished = _after_item(None, finished)
                # a repair whose download was removed or cancelled by hand
                # is otherwise only settled after the next item
                if time.monotonic() - last_settle >= SETTLE_SECONDS:
                    last_settle = time.monotonic()
                    _settle_repairs()
                time.sleep(IDLE_SECONDS)
                continue
            current_item_id = item["id"]
            try:
                status = _process(item)
            finally:
                current_item_id = None
            _settle_repairs()
            _refresh_report(item, status)
        except Exception:
            logger.exception("Queue worker error")
            if item:
                try:
                    db.set_queue_status(item["id"], "failed")
                except Exception:
                    pass
            time.sleep(IDLE_SECONDS)
        finished = _after_item(status, finished)


def _refresh_report(item, status):
    """The library check shows what an item just put on disk."""
    if status not in ("completed", "parked", "portion"):
        return
    try:
        from . import completeness

        completeness.refresh_series(item.get("series_url"))
    except Exception:
        logger.exception("Could not refresh the library report")


def _settle_repairs():
    """A broken file that was downloaded again gets settled now, and so does
    a file swapped for a better version."""
    try:
        from . import completeness

        completeness.settle_repairs()
    except Exception:
        logger.exception("Could not settle file repairs")
    try:
        from . import upgrades

        if upgrades.pending():
            upgrades.settle_swaps()
    except Exception:
        logger.exception("Could not settle upgrade swaps")


def settle_repairs_soon():
    """Settle open repairs in the background, e.g. after a queue item holding
    a repair download was removed or cancelled. Never blocks the caller."""
    try:
        from . import completeness

        if not completeness.repairs_pending():
            return
    except Exception:
        logger.exception("Could not look at the open file repairs")
        return
    threading.Thread(
        target=_settle_repairs, name="aniworld-settle-repairs", daemon=True
    ).start()


def _after_item(status, finished):
    """Call the webhook once the queue runs dry, if anything finished on the way.

    `finished` counts the items that completed since the queue was last empty.
    A queue that only held failed or cancelled items has nothing new on disk,
    so it does not call the webhook. Returns the new count. Never raises, the
    worker thread must survive anything that goes wrong here.
    """
    if status == "completed":
        finished += 1
    if status == "portion" and not finished:
        # New files for the media server, but nothing is done yet to report
        webhook.queue_finished(1)
    if not finished:
        return 0
    try:
        if db.get_next_queued() or db.get_running():
            return finished
    except Exception:
        logger.exception("Could not check whether the queue is empty")
        return finished
    webhook.queue_finished(finished)
    try:
        from . import telegram

        link = f"\n{telegram.base_url()}/history"
        telegram.push(
            "done",
            f"✅ Warteschlange fertig: {finished} Download(s) geladen.{link}",
            f"✅ Queue finished: {finished} download(s) done.{link}",
        )
    except Exception:
        logger.exception("Telegram message failed")
    return 0


def _episode_request(entry):
    """Normalise a queued entry into (url, extra episode kwargs)."""
    if not isinstance(entry, dict):
        return str(entry), {}

    url = (entry.get("url") or "").strip()
    extra = {}
    if entry.get("selected_pages") is not None:
        extra["selected_pages"] = entry["selected_pages"]
    if entry.get("series_url"):
        extra["_series_url"] = entry["series_url"]
    extra["_format"] = entry.get("mangafire_format", mangafire_format())
    return url, extra


def _build_episode(url, extra, item, selected_path):
    url = normalize_url(url)
    provider = resolve_provider(url)
    kwargs = {
        "url": url,
        "selected_language": item["language"],
        "selected_provider": item["provider"],
    }

    series = None
    if provider.name == "MangaFire":
        series_url = extra.get("_series_url") or url.rstrip("/").rsplit("/", 2)[0]
        series_url = normalize_url(series_url)
        try:
            series = provider.series_cls(url=series_url)
        except Exception:
            series = None
        kwargs["format"] = extra.get("_format") or mangafire_format()

    # MegaKino episodes build their own series context internally
    if series is not None and provider.name != "MegaKino":
        kwargs["series"] = series
    if "selected_pages" in extra:
        kwargs["selected_pages"] = extra["selected_pages"]
    if selected_path:
        kwargs["selected_path"] = selected_path

    return provider, provider.episode_cls(**kwargs)


# Only a dub can be told from the file: the language of its sound
_DUB_AUDIO = {"German Dub": "deu", "English Dub": "eng"}


def _already_there(episode, item):
    """The file that holds this episode in this language under another name.

    The download itself only knows the name it would write. A file another tool
    named would get a second copy beside it. None when there is none, or when it
    is not certain: then the download goes on as always.
    """
    from ..models.common.common import check_downloaded
    from ..models.common.numbering import (
        downloaded_episode_owners,
        season_episode_context,
    )
    from ..models.common.titles import is_season_folder
    from .media import episode_files_in_folder, episode_keys

    audio = _DUB_AUDIO.get(item["language"])
    # A swap or a repair wants the new file, whatever is there
    if not audio or item.get("source") in ("upgrade", "repair"):
        return None
    try:
        target = episode._episode_path
        keys = set(episode_keys(target.name))
        if not keys or target.exists():
            return None
        folder = target.parent
        if is_season_folder(folder.name):
            folder = folder.parent
        base = getattr(episode, "selected_path", None)
        if not folder.is_dir() or (base and folder.samefile(base)):
            return None  # episodes without a folder of their own
        have = episode_files_in_folder(folder)
        if not keys & set(have):
            return None
        owners = downloaded_episode_owners(
            season_episode_context(episode), have, strict=False, ambiguous_urls=set()
        )
        for owner, url in owners.items():
            file = owner[0] if isinstance(owner, tuple) else owner
            if url == episode.url and audio in check_downloaded(file)["audio_langs"]:
                return file
    except Exception:
        logger.debug("Could not look for %s under another name", item, exc_info=True)
    return None


def _captcha_hint(provider, error):
    """Kinox guards downloads with a captcha every visitor gets.

    Attach the title page so the UI can offer a "solve it, then retry" button.
    """
    try:
        from ..models.kinox.series import KINOX_CAPTCHA_MARKER, kinox_captcha_page_url

        if provider and provider.name == "Kinox" and KINOX_CAPTCHA_MARKER in str(error):
            return kinox_captcha_page_url
    except Exception:
        pass
    return None


def _process(item):
    """Download every episode of a queue item. Returns its final status."""
    from ..models.common.common import DownloadCancelled
    from ..models.common.http import CaptchaAhead
    from ..playwright import captcha

    queue_id = item["id"]
    entries = json.loads(item["episodes"])
    selected_path = paths.target_path(item["language"], item.get("custom_path_id"))
    # Never start writing onto a nearly full or missing disk
    problem = _wait_for_room(queue_id, selected_path)
    if problem and item.get("portion"):
        db.set_queue_status(queue_id, "queued")  # still parked, asked again later
        portions.finished(item, 0, [])
        return "parked"
    if problem:
        logger.error("Not starting queue item %s: %s", queue_id, problem)
        db.update_queue_errors(queue_id, [{"url": "", "error": problem}])
        db.set_queue_status(queue_id, "failed")
        return "failed"
    # A run restarted after a crash or deploy must not keep the
    # errors of the run before, they would mark it "partly failed"
    db.update_queue_errors(queue_id, [])
    errors = []
    failed = []  # (index, entry) of episodes that failed on the first pass
    last_error = []  # text of the failure of the episode just attempted
    parked = {}  # index -> entry: a captcha nobody solved, set aside
    quiet = portions.unattended(item)  # park at a captcha instead of opening it
    portion = bool(item.get("portion"))
    asked = []  # episodes a captcha was wanted for, with nobody there

    def download_without_captcha(episode, url, extra):
        """Download from wherever no captcha is asked for, and return that
        episode. When every site wants one, the original site shows its own."""

        def build(address):
            return _build_episode(address, extra, item, selected_path)[1]

        with captcha.stop_before_captcha():
            try:
                episode.download()
                return episode
            except CaptchaAhead:
                logger.info("%s asks for a captcha, looking elsewhere", url)
            for twin in mirror.elsewhere(episode, build):
                try:
                    twin.download()
                except DownloadCancelled:
                    raise
                except Exception as exc:
                    if any(db.cancel_flags(queue_id)):
                        raise
                    logger.info("%s does not help either: %s", twin.url, exc)
                else:
                    logger.info("Loaded %s instead of %s", twin.url, url)
                    return twin
        if quiet:
            raise CaptchaAhead(f"A captcha is needed for {url}")
        episode = build(url)
        episode.download()
        return episode

    def download_quietly(episode):
        with captcha.stop_before_captcha():
            episode.download()

    def attempt(index, entry, *, last_try, shown=None):
        """Download one episode. True on success; records the failure if final."""
        url, extra = _episode_request(entry)
        provider = None
        episode = None
        started_mono, started_wall = time.monotonic(), time.time()

        def episode_path():
            try:
                return getattr(episode, "_episode_path", None)
            except Exception:
                return None

        def remember(status, error=None, path=None):
            # Download history / statistics, never fatal
            history.record(
                queue_id=queue_id,
                item=item,
                episode_url=url,
                status=status,
                hoster=getattr(episode, "selected_provider", "") or "",
                error=error,
                path=path or (episode_path() if status in ("ok", "present") else None),
                seconds=time.monotonic() - started_mono,
            )
            if status == "ok":
                webhook.episode_finished()
                # A film taken in cinema quality is watched for the HD copy
                try:
                    from . import upgrades

                    upgrades.note_download(item, url, episode_path(), episode)
                except Exception:  # pragma: no cover - never breaks a download
                    logger.debug("Could not note the download for upgrades")

        try:
            # The retry pass keeps the bar at the end instead of
            # jumping back to the failed episode's position
            db.update_queue_progress(queue_id, index if shown is None else shown, url)
            # A whole season can fill the disk part way through
            no_room = disk_guard.check(selected_path)
            if no_room:
                raise OSError(no_room)
            provider, episode = _build_episode(url, extra, item, selected_path)
            there = _already_there(episode, item)
            if there:
                logger.info("%s is there already: %s", url, there)
                remember("present", path=there)
                return True
            # Tells the captcha module to stream its browser into this queue item
            captcha._local.queue_id = queue_id
            try:
                from . import upgrades

                upgrades.begin(item, url)
                if upgrades.occupied(item, episode_path()):
                    raise RuntimeError(
                        "Another copy already lies where the new version would go"
                    )
                if mirror.avoids_captcha(provider, item):
                    episode = download_without_captcha(episode, url, extra)
                elif quiet:
                    download_quietly(episode)
                else:
                    episode.download()
            finally:
                captcha._local.queue_id = None
            remember(history.file_status(episode_path(), started_wall))
            return True
        except Exception as exc:
            captcha._local.queue_id = None
            last_error.append(str(exc))
            # A force cancel kills the download on purpose. Whatever it raised
            # on the way down is the cancel, not a failure worth showing.
            if db.cancel_flags(queue_id)[1]:
                logger.info("Download of %s stopped by force cancel", url)
                return False
            if quiet and isinstance(exc, CaptchaAhead):
                logger.info("%s asks for a captcha, the rest waits", url)
                asked.append(url)
                parked[index] = entry
                return False
            # Nobody solved the captcha in time. Trying again right
            # away only waits again, so the episode is parked for later.
            if _captcha_unsolved(exc) and not db.cancel_flags(queue_id)[0]:
                logger.warning("Captcha not solved for %s, parking the episode", url)
                captcha_push.missed()
                remember("retry", exc)
                parked[index] = entry
                return False
            # Every hoster failed: the sister site (aniworld <-> s.to) may
            # still have the episode, saved under the usual name
            if (
                episode is not None
                and mirror.applies(provider, exc)
                and not db.cancel_flags(queue_id)[0]
            ):
                twin = None
                try:
                    twin = mirror.mirror_episode(
                        episode,
                        lambda u: _build_episode(u, extra, item, selected_path)[1],
                    )
                    if twin is not None:
                        logger.warning(
                            "All hosters of %s failed, loading %s instead",
                            url,
                            twin.url,
                        )
                        captcha._local.queue_id = queue_id
                        try:
                            twin.download()
                        finally:
                            captcha._local.queue_id = None
                        episode = twin
                        remember(history.file_status(episode_path(), started_wall))
                        return True
                except Exception as mirror_exc:
                    captcha._local.queue_id = None
                    logger.warning(
                        "Sister site failed too for %s: %s",
                        getattr(twin, "url", url),
                        mirror_exc,
                    )
                    exc = RuntimeError(f"{exc} | Sister site: {mirror_exc}")
                    last_error[-1] = str(exc)
            if not last_try and not db.cancel_flags(queue_id)[0]:
                logger.warning(
                    "Download failed for %s: %s (will retry at the end)", url, exc
                )
                remember("retry", exc)
                return False
            logger.error("Download failed for %s: %s", url, exc)
            remember("failed", exc)
            failure = {"url": url, "error": str(exc)}
            page_url = _captcha_hint(provider, exc)
            if page_url:
                failure["captcha_url"] = page_url(url)
            errors.append(failure)
            db.update_queue_errors(queue_id, errors)
            return False

    def stop_if_cancelled(index):
        cancelled, forced = db.cancel_flags(queue_id)
        if not cancelled:
            return None
        logger.info(
            "Download %s for queue item %s",
            "force cancelled" if forced else "cancelled",
            queue_id,
        )
        # a forced stop killed this episode part way, it does not count
        done = index if forced else index + 1
        db.update_queue_progress(queue_id, done, "")
        # asking to stop after the last episode still leaves everything on disk
        everything_done = (
            not forced
            and done >= len(entries)
            and not errors
            and not failed
            and not parked
        )
        status = "completed" if everything_done else "cancelled"
        db.set_queue_status(queue_id, status)
        if everything_done and item.get("source") == "discord":
            _notify_discord(item)
        return status

    # A dropped connection or a hoster hiccup usually passes, so an episode
    # that fails gets one more try once the rest is done instead of being lost
    # in a queue item that still reads "completed".
    def wait_while_paused():
        """Hold between episodes while the queue is paused or the disk is full.
        A cancel still gets through, stop_if_cancelled runs right after."""
        while queue_pause.blocked() and not db.cancel_flags(queue_id)[0]:
            time.sleep(_PAUSE_POLL)
        _wait_for_room(queue_id, selected_path)

    def finish_parked():
        """Hand the parked episodes over. True when the whole item got parked."""
        if not parked:
            return False
        waiting = [parked[i] for i in sorted(parked)]
        whole = len(waiting) == len(entries)
        try:
            db.park_episodes(item, waiting, whole_item=whole)
        except Exception:
            logger.exception("Could not park episodes of queue item %s", queue_id)
            # never lose them silently: they show as failed episodes instead
            for entry in waiting:
                errors.append(
                    {
                        "url": _episode_request(entry)[0],
                        "error": "Captcha was not solved in time",
                    }
                )
            parked.clear()
            try:
                db.update_queue_errors(queue_id, errors)
            except Exception:
                logger.exception("Could not store errors of queue item %s", queue_id)
            return False
        if not whole:
            try:
                db.shrink_queue_item(
                    queue_id, [e for i, e in enumerate(entries) if i not in parked]
                )
            except Exception:
                # parked already; the item keeps them listed, which only
                # means they show twice until the next retry
                logger.exception("Could not shrink queue item %s", queue_id)
        logger.info(
            "Queue item %s: %d episode(s) parked until the captcha is solved",
            queue_id,
            len(waiting),
        )
        return whole

    retry = True
    throttled = 0  # throttled episodes in a row
    pauses = 0  # throttle pauses taken in this item
    unsolved = 0  # captchas in a row nobody solved
    no_video = 0  # episodes in a row the site had no player for
    for index, entry in enumerate(entries):
        # A portion never holds up what somebody queued meanwhile
        if portion and index and unsolved < _CAPTCHA_STREAK and db.get_next_queued():
            unsolved = _CAPTCHA_STREAK
        # Two captchas in a row went unsolved, nobody is there. Park
        # the rest untried instead of waiting minutes per episode.
        if unsolved >= _CAPTCHA_STREAK:
            parked[index] = entry
            continue
        wait_while_paused()
        status = stop_if_cancelled(index - 1) if db.cancel_flags(queue_id)[0] else None
        if status:
            return status
        last_error.clear()
        ok = attempt(index, entry, last_try=not retry)
        unsolved = unsolved + 1 if index in parked else 0
        if asked:
            unsolved = _CAPTCHA_STREAK  # every further one gets the same answer
        elif portion and not ok and _site_in_trouble(last_error):
            unsolved = _CAPTCHA_STREAK  # what waited so far can wait on
        if (
            not ok
            and retry
            and index not in parked
            and not db.cancel_flags(queue_id)[0]
        ):
            failed.append((index, entry))
        # The same page for every episode: the rest and a second try only
        # ask the site for nothing.
        no_video = no_video + 1 if not ok and _site_has_no_video(last_error) else 0
        if portion:
            no_video = 0
        if no_video >= _NO_VIDEO_STREAK:
            logger.warning(
                "The site has no player for queue item %s, stopping there", queue_id
            )
            listed = {e["url"] for e in errors}
            missing = [e for _, e in failed] + entries[index + 1 :]
            errors.extend(
                {"url": u, "error": last_error[-1]}
                for u in (_episode_request(e)[0] for e in missing)
                if u not in listed
            )
            db.update_queue_errors(queue_id, errors)
            failed.clear()
            break
        # A site that throttles fails episode after episode. Back off
        # instead of burning through the rest of the season.
        if not ok and not portion and _throttled(last_error):
            throttled += 1
            if throttled >= queue_pause.THROTTLE_STREAK and pauses < len(
                queue_pause.THROTTLE_STEPS
            ):
                seconds = queue_pause.throttle(pauses, item.get("title") or "")
                pauses += 1
                throttled = 0
                logger.warning(
                    "Queue item %s looks throttled, pausing the queue for %d min",
                    queue_id,
                    seconds // 60,
                )
        else:
            throttled = 0
        status = stop_if_cancelled(index)
        if status:
            return status

    if failed:
        resume_at = time.monotonic() + _RETRY_PAUSE
        while (left := resume_at - time.monotonic()) > 0:
            if db.cancel_flags(queue_id)[0]:
                break
            time.sleep(min(left, 1))
        for index, entry in failed:
            if unsolved >= _CAPTCHA_STREAK:
                parked[index] = entry
                continue
            wait_while_paused()
            if db.cancel_flags(queue_id)[0]:
                status = stop_if_cancelled(len(entries) - 1)
                if status:
                    return status
            attempt(index, entry, last_try=True, shown=len(entries) - 1)
            unsolved = unsolved + 1 if index in parked else 0
            if asked:
                unsolved = _CAPTCHA_STREAK
            status = stop_if_cancelled(len(entries) - 1)
            if status:
                return status

    if portion:
        loaded = len(entries) - len(parked) - len(errors)
        portions.finished(item, loaded, asked)
        if parked:
            # The rest stays in this item: a new one for every portion would
            # fill the queue page with finished ones
            waiting = [parked[i] for i in sorted(parked)]
            db.park_episodes(item, waiting, whole_item=True)
            return "portion" if loaded else "parked"
        db.clear_parked(queue_id)
    elif finish_parked():
        return "parked"
    done = len(entries) - len(parked)
    db.update_queue_progress(queue_id, done, "")
    status = "failed" if errors and len(errors) == done else "completed"
    db.set_queue_status(queue_id, status)

    if status == "completed" and item.get("source") == "discord":
        _notify_discord(item)
    return status


def _notify_discord(item):
    try:
        from .discord_bot import notify_completed

        media_type = "movie" if int(item.get("total_episodes") or 1) <= 1 else "series"
        notify_completed(
            item.get("title") or "Unknown",
            media_type,
            item.get("language") or "",
            item.get("discord_user_id"),
        )
    except Exception as exc:
        logger.info("Discord completion notice skipped: %s", exc)
