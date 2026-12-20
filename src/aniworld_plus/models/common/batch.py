"""Running an action over many episodes without one failure ending the run.

A season is a batch. One dead hoster link, one 403, one captcha in the middle of
it should cost you that episode, not the eleven after it. Before this, the first
exception escaped all the way to the CLI's catch-all, which printed "An
unexpected error occurred" and quit, leaving the rest of the season undownloaded
and no way to resume short of invoking each episode by hand.

Ctrl+C is deliberately still fatal. `except Exception` does not catch
KeyboardInterrupt, since that inherits from BaseException, so pressing Ctrl+C
stops everything immediately instead of being logged as a failed episode and
having the loop grind on through the rest of the season.
"""

from ...config import logger
from .common import DownloadCancelled
from .http import PlayerVerificationTimeout


class EpisodesFailed(Exception):
    """Some episodes of a season/series/URL failed; they were already reported.

    Raised instead of a generic RuntimeError so callers can exit with status 1
    without a traceback and without printing the same summary a second time.
    """

    def __init__(self, failures, total=None):
        self.failures = list(failures or [])
        self.total = total
        seasons = sum(
            isinstance(item, tuple) and str(item[0]).startswith("Season ")
            for item in self.failures
        )
        message = f"{len(self.failures) - seasons} episode(s) failed"
        if seasons:
            message = f"{seasons} season(s) and " + message
        if total:
            message += f" (of {total})"
        super().__init__(message)


def _label(episode):
    """Something short and recognisable to print when an episode fails."""
    season = getattr(episode, "season", None)
    try:
        number = getattr(episode, "episode_number", None)
    except Exception:
        # Title-based numbering may be the metadata lookup that just failed.
        number = getattr(episode, "season_episode_number", None)
    season_number = getattr(season, "season_number", None)
    if season_number is not None and number is not None:
        return f"S{season_number:02d}E{number:02d}"
    if number is not None:
        return f"Episode {number}"
    return getattr(episode, "url", "") or "unknown episode"


def run_each(episodes, action):
    """Run `action` on every episode, carrying on past the ones that fail.

    Returns the list of (label, error) that failed, so the caller can decide
    what to do with an incomplete run.
    """
    return run_batch(
        episodes, action, lambda episode: getattr(episode, action)(), _label
    )


def run_seasons(seasons, action):
    """Keep both season and episode failures without abandoning later seasons.

    A season that fails as a whole (its page did not load, say) is recorded as
    "Season N" and the next season still runs. Cancelling and a player check
    that timed out still stop everything.
    """
    failures = []
    for index, season in enumerate(seasons, 1):
        try:
            failures.extend(getattr(season, action)() or [])
        except (DownloadCancelled, PlayerVerificationTimeout):
            raise
        except Exception as exc:
            try:
                number = season.season_number
            except (AttributeError, ValueError):
                number = index
            name = f"Season {number}"
            logger.error("%s failed: %s", name, exc)
            failures.append((name, exc))
    return failures


def _has_season_failure(exc):
    return any(
        isinstance(item, tuple) and str(item[0]).startswith("Season ")
        for item in exc.failures
    )


def run_batch(items, action, run, label):
    """Run each item independently and report failures after the batch."""
    items = list(items)
    failures = []

    for item in items:
        try:
            run(item)
        except DownloadCancelled:
            # Cancelling ends the whole batch, not just this item.
            raise
        except EpisodesFailed as exc:
            # The episodes were logged and summarised where they failed.
            failures.append((label(item), exc))
        except Exception as exc:
            # KeyboardInterrupt is not an Exception, so Ctrl+C still gets out
            # of here untouched and stops the whole run.
            name = label(item)
            # The terminal gets it once, in the summary below; the log file
            # keeps a line per failure. The traceback is debug only, or a
            # season with three dead links buries the summary under three.
            logger.info("%s failed: %s", name, exc)
            logger.debug("%s traceback", name, exc_info=True)
            failures.append((name, exc))

    # A single item that only failed inside (a season whose episodes already
    # printed their own summary) needs no second summary around it.
    # A season that failed as a whole was only logged, so say it here.
    already_reported = len(items) == 1 and all(
        isinstance(exc, EpisodesFailed) and not _has_season_failure(exc)
        for _label_, exc in failures
    )
    if not already_reported:
        report(len(items), failures, action)
    return failures


def report(total, failures, action="download"):
    """Print what happened, but only when there is something worth saying."""
    if not failures:
        return
    from ...console_messages import result

    done = total - len(failures)
    verb = {"download": "Downloaded", "watch": "Watched", "syncplay": "Played"}.get(
        str(action).lower(), f"{str(action).capitalize()}ed"
    )
    lines = [f"\n{verb} {done} of {total}. {len(failures)} failed:"]
    lines.extend(f"  {label}: {exc}" for label, exc in failures)
    result("\n".join(lines))
