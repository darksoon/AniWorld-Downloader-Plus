"""The classic ``aniworld`` command: parse, run setup actions, process URLs.

--version, --help and --examples are answered before the configuration is
loaded, so they neither create ~/.aniworld nor touch the .env or log file.
Expected problems end with a one-line message and a fixed exit code:
0 success, 1 failures, 2 usage errors, 130 cancelled.
"""

import os
import sys
import traceback

from . import console_messages as msg
from .appinfo import VERSION
from .arguments import (
    build_parser,
    configure_output,
    ineffective_flag_warnings,
    parse_args,  # noqa: F401 (compatibility API)
    parse_cli,
    run_setup_actions,
    version_text,
)
from .constants import (
    ACTION_METHODS,
    EXIT_CANCELLED,
    EXIT_FAILURE,
    EXIT_OK,
    EXIT_USAGE,
)
from .errors import CliError, OperationCancelled
from .logger import (
    CLI_LOG_FILE_NAME,
    LOG_FILE_NAME,
    get_logger,
    log_exception_to_file,
    use_log_file,
)

logger = get_logger(__name__)

MENU_SITES = ("AniWorld", "SerienStream")
NO_TERMINAL_HINT = (
    "Pass URLs with --no-menu, use --episode-file, or start the web UI with --web-ui."
)


# Loaded on first use: providers imports the configuration (.env).
def normalize_url(url):
    from .providers import normalize_url as normalize

    return normalize(url)


def resolve_provider(url):
    from .providers import resolve_provider as resolve

    return resolve(url)


def set_terminal_title():
    """Set the terminal title if running in a TTY"""
    if sys.stdout.isatty():
        title = f"AniWorld-Downloader Plus v.{VERSION}"
        print(f"\033]0;{title}\007", end="", flush=True)


def is_interactive():
    """True when a person can answer prompts (stdin and stdout are terminals)."""
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def require_terminal(what):
    if not is_interactive():
        raise CliError(
            f"{what} needs an interactive terminal.",
            EXIT_USAGE,
            hint=NO_TERMINAL_HINT,
        )


def validate_action(action: str):
    if action not in ACTION_METHODS.values():
        raise ValueError(f"Invalid action: {action}")


def _episode_total(obj):
    episodes = getattr(obj, "__dict__", {}).get("episodes")
    return len(episodes) if isinstance(episodes, list) else None


def run_action(obj, action: str):
    from .models.common import run_each
    from .models.common.batch import EpisodesFailed

    validate_action(action)
    result = getattr(obj, action)()
    if isinstance(result, list) and result:
        raise EpisodesFailed(result, total=_episode_total(obj))
    if (
        action not in {"watch", "syncplay"}
        or os.getenv("ANIWORLD_KEEP_WATCHING") != "1"
    ):
        return
    season = getattr(obj, "season", None)
    if season is None:
        return
    episodes = list(season.episodes)
    for index, episode in enumerate(episodes):
        if episode.url != obj.url:
            continue
        following = episodes[index + 1 :]
        for next_episode in following:
            for setting in ("selected_path", "selected_language", "selected_provider"):
                setattr(next_episode, setting, getattr(obj, setting))
        failures = run_each(following, action)
        if failures:
            raise EpisodesFailed(failures, total=len(following))
        break


def model_for_url(url):
    # s.to is retired; its links keep working on the active host.
    url = normalize_url(str(url).strip().replace("://s.to", "://serienstream.to"))
    provider = resolve_provider(url)
    # A video URL is one episode even when a site's franchise pattern overlaps.
    for pattern, model in (
        (provider.episode_pattern, provider.episode_cls),
        (provider.season_pattern, provider.season_cls),
        (provider.series_pattern, provider.series_cls),
    ):
        if pattern and pattern.fullmatch(url):
            return model(url=url)
    raise ValueError(f"Invalid URL for provider: {url}")


# =========================
# Dry run
# =========================
def _has(obj, name):
    # Looked up on the class (or the instance dict) so that an episode model
    # is never asked for a lazy property that would fetch something.
    return hasattr(type(obj), name) or name in getattr(obj, "__dict__", {})


def _episodes_of(obj):
    """Episodes behind a series, season or episode model."""
    if _has(obj, "seasons"):
        return [episode for season in obj.seasons for episode in season.episodes]
    if _has(obj, "episodes"):
        return list(obj.episodes)
    return [obj]


def dry_run(items):
    """Print what a download would fetch or skip, and where. Downloads nothing.

    ``items`` are URLs or already built episode models. Only the episode lists
    are resolved; no hoster is asked for a stream.
    """
    from pathlib import Path

    from .models.common.batch import _label

    planned = present = problems = 0
    for item in items:
        heading = item if isinstance(item, str) else getattr(item, "url", str(item))
        try:
            obj = model_for_url(item) if isinstance(item, str) else item
            episodes = _episodes_of(obj)
        except Exception as exc:
            msg.error(f"{heading}: {exc}")
            problems += 1
            continue
        msg.result(heading)
        if not episodes:
            msg.result("  (no episodes)")
        for episode in episodes:
            label = _label(episode)
            try:
                path = Path(episode._episode_path)
            except Exception as exc:
                msg.result(f"  {label}  ?         could not work out the file ({exc})")
                problems += 1
                continue
            if path.exists():
                present += 1
                msg.result(f"  {label}  exists    {path}")
            else:
                planned += 1
                msg.result(f"  {label}  download  {path}")
    msg.result(
        f"\nDry run: {planned} to download, {present} already present"
        + (f", {problems} could not be checked" if problems else "")
        + ". Nothing was downloaded."
    )
    return EXIT_FAILURE if problems else EXIT_OK


# =========================
# Running
# =========================
def run_urls(urls, action, dry=False):
    """Process URLs one after another; one failure does not stop the rest."""
    from .models.common.batch import run_batch

    if dry:
        return dry_run(urls)
    failures = run_batch(
        urls,
        action,
        lambda url: run_action(model_for_url(url), action),
        str,
    )
    return EXIT_FAILURE if failures else EXIT_OK


def run_menu(url, provider, action, args):
    """Let the user pick episodes of a series, then run the chosen action."""
    from . import menu
    from .models.common import run_each

    require_terminal("The episode menu")
    preselect = next(
        (label for label, method in ACTION_METHODS.items() if method == action),
        None,
    )
    result = menu.app(
        url=url,
        default_action=preselect if args.action else None,
        aniskip=os.getenv("ANIWORLD_ANISKIP") == "1",
    )
    if not result:
        msg.info("Cancelled.")
        return EXIT_CANCELLED

    episodes = result.get("episodes") or []
    if not episodes:
        msg.warn("No episodes selected, nothing to do.")
        return EXIT_CANCELLED

    chosen = result.get("action")
    if chosen not in ACTION_METHODS:
        raise CliError(f"Unknown action from the menu: {chosen}")
    method_name = ACTION_METHODS[chosen]
    os.environ["ANIWORLD_ANISKIP"] = "1" if result.get("aniskip") else "0"

    built = []
    failures = []
    # Building an episode hits the network too, so a title that has gone
    # missing has to be survivable in the same way the action itself is.
    for episode_url in episodes:
        try:
            built.append(
                provider.episode_cls(
                    url=episode_url,
                    selected_path=result.get("path"),
                    selected_language=result.get("language"),
                    selected_provider=result.get("provider"),
                )
            )
        except Exception as exc:
            logger.error("Could not load %s: %s", episode_url, exc)
            failures.append((episode_url, exc))

    if args.dry_run and method_name == "download":
        return max(dry_run(built), EXIT_FAILURE if failures else EXIT_OK)

    failures.extend(run_each(built, method_name))
    # Non-zero so scripts and cron jobs still notice an incomplete run
    return EXIT_FAILURE if failures else EXIT_OK


def run_interactive_url(url, action, args):
    url = normalize_url(url.strip().replace("://s.to", "://serienstream.to"))
    try:
        provider = resolve_provider(url)
    except ValueError as exc:
        from .constants import SUPPORTED_SITES

        raise CliError(
            str(exc), hint=f"Supported sites: {', '.join(SUPPORTED_SITES)}."
        ) from None
    is_series = provider.name in MENU_SITES and not (
        provider.episode_pattern.fullmatch(url)
        or provider.season_pattern.fullmatch(url)
    )
    if is_series:
        return run_menu(url, provider, action, args)
    return run_urls([url], action, args.dry_run)


def run_interactive(args, action):
    """Search (without URLs) or open each URL, with the menu for series."""
    urls = list(args.url)
    if not urls:
        from .search import search

        require_terminal("The interactive search")
        url = search()
        if not url:
            return EXIT_FAILURE
        urls = [url]

    codes = []
    for url in urls:
        try:
            codes.append(run_interactive_url(url, action, args))
        except OperationCancelled:
            codes.append(EXIT_CANCELLED)
        except CliError as exc:
            if len(urls) == 1:
                raise
            msg.error(f"{url}: {exc}", hint=exc.hint)
            codes.append(exc.code)
        except Exception as exc:
            if len(urls) == 1:
                raise
            logger.error("%s failed: %s", url, exc)
            logger.debug("%s traceback", url, exc_info=True)
            codes.append(EXIT_FAILURE)

    if any(code not in (EXIT_OK, EXIT_CANCELLED) for code in codes):
        return EXIT_FAILURE
    if codes and all(code == EXIT_CANCELLED for code in codes):
        return EXIT_CANCELLED
    return EXIT_OK


def start_web_ui(args):
    from .web import start_web_ui as start

    host = "0.0.0.0" if args.web_expose else "127.0.0.1"
    force_sso = args.web_force_sso
    sso_enabled = args.web_sso or force_sso
    auth_enabled = args.web_auth or force_sso

    if sso_enabled:
        oidc_vars = [
            "ANIWORLD_OIDC_ISSUER_URL",
            "ANIWORLD_OIDC_CLIENT_ID",
            "ANIWORLD_OIDC_CLIENT_SECRET",
        ]
        missing = [v for v in oidc_vars if not os.environ.get(v, "").strip()]
        if missing:
            if force_sso:
                raise CliError(
                    f"--web-force-sso requires OIDC env vars: {', '.join(missing)}",
                    hint="Set the variables in your .env file.",
                )
            msg.warn(
                f"--web-sso enabled but OIDC env vars not set: {', '.join(missing)}\n"
                "SSO login will not be available. Set the variables in your .env file."
            )
            sso_enabled = False

    start(
        host=host,
        port=args.web_port,
        open_browser=not args.no_browser,
        auth_enabled=auth_enabled,
        sso_enabled=sso_enabled,
        force_sso=force_sso,
    )
    return EXIT_OK


# =========================
# Errors
# =========================
def _wants_version(argv):
    for arg in argv:
        if arg == "--":
            return False
        if arg in ("-V", "--version"):
            return True
    return False


def _exit_code(exc: SystemExit):
    code = exc.code
    if code is None:
        return EXIT_OK
    if isinstance(code, int):
        return code
    print(code, file=sys.stderr)
    return EXIT_FAILURE


def _is_network_error(err):
    if isinstance(err, (ConnectionError, TimeoutError)):
        return True
    try:
        from niquests.exceptions import RequestException
    except ImportError:  # pragma: no cover
        return False
    from urllib.error import URLError

    return isinstance(err, (RequestException, URLError))


def _report_unexpected(err):
    log_exception_to_file("Unexpected error")
    if os.getenv("ANIWORLD_DEBUG_MODE") == "1":
        traceback.print_exc()
    if _is_network_error(err):
        msg.error(
            f"Network problem: {err}",
            hint="Check your connection and try again. " + msg.log_hint(),
        )
    else:
        msg.error(f"Unexpected error: {err}", hint=msg.log_hint())
    return EXIT_FAILURE


def aniworld(argv=None):
    """Main entry point; returns the exit code."""
    argv = list(sys.argv[1:] if argv is None else argv)

    # Before anything else: fast, offline, no files touched.
    if _wants_version(argv):
        print(version_text())
        return EXIT_OK

    parser = build_parser()
    try:
        args = parse_cli(argv, parser)
    except SystemExit as exc:  # --help or a usage error
        return _exit_code(exc)

    use_log_file(LOG_FILE_NAME if args.web_ui else CLI_LOG_FILE_NAME)
    configure_output(args)

    try:
        for warning in ineffective_flag_warnings(args):
            msg.warn(warning)

        code = run_setup_actions(args, parser)
        if code is not None:
            return code

        logger.debug("Starting AniWorld-Downloader...")
        set_terminal_title()

        if args.web_ui:
            return start_web_ui(args)

        action = ACTION_METHODS[args.action or "Download"]
        no_menu = os.getenv("ANIWORLD_NO_MENU") == "1"
        if no_menu and not args.url:
            raise CliError(
                "No URLs given, and the menu is turned off (ANIWORLD_NO_MENU=1).",
                EXIT_USAGE,
                hint="Pass one or more URLs or use --episode-file.",
            )
        if no_menu or args.episode_file:
            return run_urls(args.url, action, args.dry_run)
        return run_interactive(args, action)

    except CliError as exc:
        if exc.code == EXIT_USAGE and str(exc).startswith("--"):
            parser.print_usage(sys.stderr)
        msg.error(str(exc), hint=exc.hint)
        return exc.code

    except (KeyboardInterrupt, OperationCancelled):
        print("\nCancelled.", file=sys.stderr)
        return EXIT_CANCELLED

    except Exception as err:
        from .models.common.http import PlayerVerificationTimeout

        if isinstance(err, PlayerVerificationTimeout):
            # The player already logged how to retry.
            return EXIT_FAILURE
        return _report_unexpected(err)


if __name__ == "__main__":
    sys.exit(aniworld())
