"""Command-line parsing for the classic ``aniworld`` command.

Parsing is pure: ``parse_cli`` only turns argv into a namespace (and exits
with status 2 on usage errors). Everything that has an effect - printing the
version, installing Anime4K shaders, reading an episode file, downloading a
--provider-url - lives in the ``handle_*`` functions below, which the entry
point calls in order. Nothing here reads the .env file, opens the log file or
touches the network at import time.
"""

import argparse
import os
import sys
from pathlib import Path

from . import console_messages as msg
from .appinfo import VERSION, check_for_update
from .constants import (
    ACTION_ALIASES,
    ACTION_METHODS,
    ANIME4K_MODES,
    EXIT_CANCELLED,
    EXIT_FAILURE,
    EXIT_OK,
    EXIT_USAGE,
    LANG_LABELS,
    LANGUAGE_ALIASES,
    SUPPORTED_PROVIDERS,
    SUPPORTED_SITES,
)
from .env import CA_BUNDLE_ENV_VARS, ENV_TEMPLATE_PATH
from .errors import CliError
from .logger import get_logger

logger = get_logger(__name__)

DEFAULT_WEB_PORT = 8080

EXAMPLES = r"""
Command-Line Examples

AniWorld Downloader supports direct downloads, playback, interactive search, and the Web UI.

Example 1: Download a Single Episode (default action)
To download episode 1 of "Demon Slayer: Kimetsu no Yaiba":
aniworld --no-menu https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Example 2: Download Multiple Episodes (default action)
To download multiple episodes of "Demon Slayer":
aniworld --no-menu \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1 \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-2

Example 3: See What Would Be Downloaded
List the episodes of a season, where they would be saved and which already exist,
without downloading anything:
aniworld --no-menu --dry-run https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1

Example 4: Watch Episodes with Aniskip
To watch an episode while skipping intros and outros:
aniworld --no-menu --action watch --aniskip \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Example 5: Syncplay with Friends (+ Keep Watching)
To Syncplay a specific episode with friends:
aniworld --no-menu --action syncplay --keep-watching \
  --syncplay-host syncplay.pl:8998 \
  --syncplay-room "MyRoom" \
  --syncplay-username "phoenixthrush" \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Language Options for Syncplay

For German Dub (also: de, ger-dub, "german dub"):
aniworld --no-menu --action syncplay --keep-watching --language ger-dub --aniskip \
  --syncplay-host syncplay.pl:8998 --syncplay-room "MyRoom" --syncplay-username "phoenixthrush" \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

For English Sub (also: en-sub, "english sub"):
aniworld --no-menu --action syncplay --keep-watching --language en-sub --aniskip \
  --syncplay-host syncplay.pl:8998 --syncplay-room "MyRoom" --syncplay-username "phoenixthrush" \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

To derive a room name from the episode filename and a shared value:
Leave --syncplay-room unset; this is not a Syncplay server password.
aniworld --no-menu --action syncplay --keep-watching --language en-sub --aniskip \
  --syncplay-host syncplay.pl:8998 --syncplay-username "phoenixthrush" \
  --syncplay-password beans \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Example 6: Download with Specific Provider and Language (default action)
To download using the VOE provider with English subtitles:
aniworld --no-menu --provider voe --language en-sub \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Example 7: Use an Episode File (default action)
To download URLs listed in a file (one URL per line, lines starting with # are skipped):
aniworld --episode-file episodes.txt --language "German Dub"

Example 8: Use a custom provider URL
Replace the example URL with a real provider page URL.
The resolved media is saved as input.mkv in the download folder
(input-2.mkv, input-3.mkv, ... when that name is taken).
Specify --provider so the matching extractor and headers are used.
aniworld --provider VOE --provider-url "https://voe.sx/e/example"

Example 9: Choose a Download Folder and Action
Set the download folder explicitly:
aniworld --no-menu --action download --output "./downloads" \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Example 10: Pick a Random Anime
Pick a random AniWorld title, then choose episodes in the terminal menu:
aniworld --random-anime

Example 11: Search SerienStream
Search for a series interactively using SerienStream:
aniworld --use-sto-search

Example 12: Configure Anime4K for Playback
Install the high-end GPU shaders and watch an episode:
aniworld --no-menu --action watch --anime4k high \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Use the low-end GPU shaders instead:
aniworld --no-menu --action watch --anime4k low \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Remove the Anime4K shaders before watching:
aniworld --no-menu --action watch --anime4k remove \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Anime4K configures MPV playback shaders; it does not upscale downloaded files.

Example 13: Start the Web UI Locally
Start the Web UI on the default port (8080) and open it in your browser:
aniworld --web-ui

Example 14: Run the Web UI on Your Network
Listen on all interfaces on port 8081, enable local accounts, and skip opening a browser:
aniworld --web-ui --web-port 8081 --web-expose --web-auth --no-browser

Example 15: Enable Web UI SSO
Install the optional SSO dependency with: python -m pip install "aniworld[sso]"
Set ANIWORLD_OIDC_ISSUER_URL, ANIWORLD_OIDC_CLIENT_ID, and
ANIWORLD_OIDC_CLIENT_SECRET in your .env first.
Enable local accounts and OIDC login:
aniworld --web-ui --web-auth --web-sso

Example 16: Require SSO Login
With the same SSO dependency and OIDC settings, allow only OIDC login:
aniworld --web-ui --web-force-sso

Example 17: Enable Debug Logging
Download an episode with detailed logs (and full tracebacks on errors):
aniworld --no-menu --debug \
  https://aniworld.to/anime/demon-slayer-kimetsu-no-yaiba/staffel-1/episode-1

Example 18: Show Help, Version, Updates, or Examples
Show the complete argument reference:
aniworld --help

Show the installed version (no network access):
aniworld --version

Look for a newer release of this build on GitHub:
aniworld --check-update

Show this list of examples:
aniworld --examples

Notes
- When the AniWorld or SerienStream browser opens, select the requested provider and language, then complete verification. In the Web UI, use Solve captcha in the queue.
- --aniskip and --keep-watching can be combined with Watch and Syncplay.
- Download is the default action. --no-menu processes URLs directly.
- URLs are positional arguments, so you can paste one or many at the end of the command.
- Choices are case-insensitive: -a download, -l ger-sub and -p voe all work.
- The selected language must be available for the episode.
- The preferred provider is tried first, with fallback to other available providers.
- AniSkip depends on available metadata and timing data.
- Site URLs and hoster availability can change.
- Exit codes: 0 success, 1 failures, 2 usage errors, 130 cancelled.
""".strip()


# =========================
# Option value types
# =========================
def _choice_key(value):
    return " ".join(str(value).replace("_", " ").replace("-", " ").split()).lower()


def _choice_type(choices, aliases=None):
    """Case-insensitive choice with aliases; unknown values reach argparse's
    own ``invalid choice`` message unchanged."""
    lookup = {_choice_key(choice): choice for choice in choices}
    for alias, target in (aliases or {}).items():
        lookup.setdefault(_choice_key(alias), target)

    def convert(value):
        return lookup.get(_choice_key(value), value)

    return convert


def _port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"invalid port: {value!r}") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(
            f"port must be between 1 and 65535, got {port}"
        )
    return port


# =========================
# Parser
# =========================
def build_parser():
    import textwrap

    sites = ", ".join(SUPPORTED_SITES)
    intro = (
        "AniWorld Downloader downloads, streams and syncplays anime, series, "
        f"movies and manga. Supported sites: {sites}."
    )
    usage_hint = (
        "Run without arguments for an interactive search, pass URLs to open "
        "them, or start the web UI with --web-ui."
    )
    description = "\n\n".join(
        textwrap.fill(paragraph, width=78) for paragraph in (intro, usage_hint)
    )
    parser = argparse.ArgumentParser(
        prog="aniworld",
        description=description,
        epilog=(
            'Run "aniworld --examples" to see more usage examples.\n'
            "Exit codes: 0 success, 1 failures, 2 usage errors, 130 cancelled."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )

    # Multi-letter single-dash options (-nm, -sto, -wP ...) keep working for
    # old scripts, but the long form is listed first in --help.

    # =========================
    # General / Core options
    # =========================
    general = parser.add_argument_group("General Options")
    general.add_argument(
        "-d",
        "--debug",
        action="store_true",
        help="Enable debug logging, show tracebacks and the startup environment",
    )
    general.add_argument(
        "-V",
        "--version",
        action="store_true",
        help="Show the installed version and exit (no network access)",
    )
    general.add_argument(
        "--check-update",
        action="store_true",
        help="Check GitHub for a newer release of this build and exit",
    )
    general.add_argument(
        "--no-menu",
        "-nm",
        action="store_true",
        help="Process the given URLs directly, without the interactive menu",
    )
    general.add_argument(
        "-x",
        "--examples",
        action="store_true",
        help="Show extended command-line examples and exit",
    )
    general.add_argument(
        "--setup-ublock",
        action="store_true",
        help="Prepare uBlock Origin Lite for use with ANIWORLD_UBLOCK=1 and exit",
    )
    verbosity = general.add_mutually_exclusive_group()
    verbosity.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Only print errors and the final summary",
    )
    verbosity.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print more progress information",
    )

    # =========================
    # Playback / Download options
    # =========================
    playback = parser.add_argument_group("Playback & Download Options")
    playback.add_argument(
        "-a",
        "--action",
        type=_choice_type(ACTION_METHODS, ACTION_ALIASES),
        choices=sorted(ACTION_METHODS.keys()),
        help="What to do with the episodes (default: Download; case-insensitive)",
    )
    playback.add_argument(
        "-l",
        "--language",
        type=_choice_type(LANG_LABELS.values(), LANGUAGE_ALIASES),
        choices=sorted(LANG_LABELS.values()),
        help=("Preferred language; also accepts de, ger-dub, ger-sub, en-sub, en-dub"),
    )
    playback.add_argument(
        "-p",
        "--provider",
        type=_choice_type(SUPPORTED_PROVIDERS),
        choices=sorted(SUPPORTED_PROVIDERS),
        help="Preferred hoster (others are tried as fallback; case-insensitive)",
    )
    playback.add_argument(
        "--aniskip",
        "-sk",
        action="store_true",
        help="Skip intros/outros when watching (AniSkip integration)",
    )
    playback.add_argument(
        "--keep-watching",
        "-kw",
        action="store_true",
        help="When watching, continue with the next episode automatically",
    )
    playback.add_argument(
        "-o",
        "--output",
        metavar="FOLDER",
        help="Download folder (default: ANIWORLD_DOWNLOAD_PATH or ~/Downloads)",
    )
    playback.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Show which episodes would be downloaded or skipped and where, "
            "without downloading"
        ),
    )

    # =========================
    # Discovery / Random
    # =========================
    discovery = parser.add_argument_group("Discovery Options")
    discovery.add_argument(
        "-r",
        "--random-anime",
        action="store_true",
        help="Open a random anime from aniworld.to",
    )
    discovery.add_argument(
        "--use-sto-search",
        "-sto",
        action="store_true",
        help="Search serienstream.to instead of aniworld.to",
    )

    # =========================
    # Anime4K
    # =========================
    a4k = parser.add_argument_group("Anime4K Options")
    a4k.add_argument(
        "-A",
        "--anime4k",
        type=_choice_type(ANIME4K_MODES),
        choices=list(ANIME4K_MODES),
        help=(
            "Install (High/Low) or remove the Anime4K shaders for mpv playback; "
            "downloaded files are not changed"
        ),
    )

    # =========================
    # Input sources
    # =========================
    inputs = parser.add_argument_group("Input Options")
    inputs.add_argument(
        "-f",
        "--episode-file",
        metavar="FILE",
        help="Text file with one URL per line (# starts a comment line)",
    )
    inputs.add_argument(
        "url",
        nargs="*",
        help="URLs of series, seasons or episodes",
    )

    # =========================
    # Provider direct URL (custom)
    # =========================
    provider = parser.add_argument_group("Provider URL Options")
    provider.add_argument(
        "--provider-url",
        "-pu",
        metavar="URL",
        help="Download one hoster page directly (needs --provider)",
    )

    # =========================
    # WebUI
    # =========================
    webui = parser.add_argument_group("WebUI Options")
    webui.add_argument(
        "-w",
        "--web-ui",
        action="store_true",
        help="Start the web UI",
    )
    webui.add_argument(
        "--web-port",
        "-wP",
        type=_port,
        default=DEFAULT_WEB_PORT,
        metavar="PORT",
        help=f"Port for the web UI, 1-65535 (default: {DEFAULT_WEB_PORT})",
    )
    webui.add_argument(
        "--no-browser",
        "-wN",
        action="store_true",
        help="Don't open the browser automatically when starting the web UI",
    )
    webui.add_argument(
        "--web-expose",
        "-wE",
        action="store_true",
        help="Bind the web UI to all interfaces (0.0.0.0) instead of localhost only",
    )
    webui.add_argument(
        "--web-auth",
        "-wA",
        action="store_true",
        help="Enable local authentication for the web UI",
    )
    webui.add_argument(
        "--web-sso",
        "-wS",
        action="store_true",
        help="Enable SSO (OIDC) login for the web UI",
    )
    webui.add_argument(
        "--web-force-sso",
        "-wFS",
        action="store_true",
        help="Force SSO-only authentication (implies --web-auth and --web-sso)",
    )

    # =========================
    # Syncplay
    # =========================
    syncplay = parser.add_argument_group(
        "Syncplay Options (used when the action is Syncplay)"
    )
    syncplay.add_argument(
        "--syncplay-host",
        "-sH",
        help="Specify the Syncplay server host",
    )
    syncplay.add_argument(
        "--syncplay-room",
        "-sR",
        help="Specify the Syncplay room name (overrides the generated name)",
    )
    syncplay.add_argument(
        "--syncplay-username",
        "-sU",
        help="Specify the Syncplay username",
    )
    syncplay.add_argument(
        "--syncplay-password",
        "-sP",
        help=(
            "Seed the generated room name. Ignored when a room is set; "
            "does not authenticate to the Syncplay server."
        ),
    )
    return parser


def parse_cli(argv=None, parser=None):
    """Parse argv without side effects; usage errors exit with status 2."""
    parser = parser or build_parser()
    args = parser.parse_args(argv)

    if args.provider_url is not None:
        if not args.provider:
            parser.error("--provider-url requires --provider")
        if not args.provider_url.strip():
            parser.error("--provider-url requires a URL")

    if args.no_menu and not args.url and not args.episode_file:
        parser.error("--no-menu needs at least one URL or --episode-file")

    if args.dry_run and args.action not in (None, "Download"):
        parser.error("--dry-run only works with the Download action")

    return args


# =========================
# Warnings for options that do nothing
# =========================
WEB_ONLY_FLAGS = (
    ("no_browser", "--no-browser"),
    ("web_expose", "--web-expose"),
    ("web_auth", "--web-auth"),
    ("web_sso", "--web-sso"),
    ("web_force_sso", "--web-force-sso"),
)
SYNCPLAY_FLAGS = (
    ("syncplay_host", "--syncplay-host"),
    ("syncplay_room", "--syncplay-room"),
    ("syncplay_username", "--syncplay-username"),
    ("syncplay_password", "--syncplay-password"),
)


def ineffective_flag_warnings(args):
    """Explain options that have no effect with the rest of the command line."""
    warnings = []
    if not args.web_ui:
        used = [flag for attr, flag in WEB_ONLY_FLAGS if getattr(args, attr)]
        if args.web_port != DEFAULT_WEB_PORT:
            used.insert(0, "--web-port")
        if used:
            warnings.append(f"{', '.join(used)} only work together with --web-ui.")
    else:
        others = [
            flag
            for flag, present in (
                ("URLs", bool(args.url)),
                ("--episode-file", bool(args.episode_file)),
                ("--action", bool(args.action)),
                ("--dry-run", args.dry_run),
                ("--no-menu", args.no_menu),
            )
            if present
        ]
        if others:
            warnings.append(
                f"{', '.join(others)} are ignored when the web UI is started."
            )

    action = args.action
    # Without an explicit action the menu may still pick Watch or Syncplay.
    menu_may_choose = action is None and not (args.no_menu or args.episode_file)
    if not menu_may_choose:
        effective = action or "Download"
        if effective != "Syncplay":
            used = [flag for attr, flag in SYNCPLAY_FLAGS if getattr(args, attr)]
            if used:
                warnings.append(
                    f"{', '.join(used)} only apply to the Syncplay action "
                    f"(current action: {effective})."
                )
        if effective == "Download":
            used = [
                flag
                for flag, present in (
                    ("--aniskip", args.aniskip),
                    ("--keep-watching", args.keep_watching),
                )
                if present
            ]
            if used:
                warnings.append(
                    f"{', '.join(used)} only apply to Watch and Syncplay, "
                    "not to downloads."
                )
        elif args.output:
            warnings.append(f"--output has no effect with the {effective} action.")

    if (args.url or args.episode_file) and (args.random_anime or args.use_sto_search):
        flags = [
            flag
            for flag, present in (
                ("--random-anime", args.random_anime),
                ("--use-sto-search", args.use_sto_search),
            )
            if present
        ]
        warnings.append(f"{', '.join(flags)} are ignored when URLs are given.")
    return warnings


# =========================
# Settings from options
# =========================
def apply_args_to_env(args):
    """Hand the chosen options to the models, which read them from os.environ."""
    if args.language:
        os.environ["ANIWORLD_LANGUAGE"] = args.language
    if args.provider:
        os.environ["ANIWORLD_PROVIDER"] = args.provider
    if args.random_anime:
        os.environ["ANIWORLD_RANDOM_ANIME"] = "1"
    if args.no_menu:
        os.environ["ANIWORLD_NO_MENU"] = "1"
    if args.aniskip:
        os.environ["ANIWORLD_ANISKIP"] = "1"
    if args.keep_watching:
        os.environ["ANIWORLD_KEEP_WATCHING"] = "1"
    if args.use_sto_search:
        os.environ["ANIWORLD_USE_STO_SEARCH"] = "1"
    if args.output:
        output_path = os.path.expanduser(args.output)
        os.environ["ANIWORLD_DOWNLOAD_PATH"] = (
            output_path if os.path.isabs(output_path) else os.path.abspath(output_path)
        )
    if args.debug:
        os.environ["ANIWORLD_DEBUG_MODE"] = "1"
    # Applied whatever the action is: the menu can still choose Syncplay.
    for attr, key in (
        ("syncplay_host", "ANIWORLD_SYNCPLAY_HOST"),
        ("syncplay_room", "ANIWORLD_SYNCPLAY_ROOM"),
        ("syncplay_username", "ANIWORLD_SYNCPLAY_USERNAME"),
        ("syncplay_password", "ANIWORLD_SYNCPLAY_PASSWORD"),
    ):
        value = getattr(args, attr)
        if value:
            os.environ[key] = value


def _print_startup_environment():
    from dotenv import dotenv_values

    sensitive_settings = {
        "ANIWORLD_ANIWORLD_REMEMBER_TOKEN",
        "ANIWORLD_DISCORD_TOKEN",
        "ANIWORLD_OIDC_CLIENT_SECRET",
        "ANIWORLD_SERIENSTREAM_REMEMBER_TOKEN",
        "ANIWORLD_SYNCPLAY_PASSWORD",
        "ANIWORLD_WEB_ADMIN_PASS",
        "ANIWORLD_WEBHOOK_BODY",
        "ANIWORLD_WEBHOOK_URL",
        "ANIWORLD_WEBHOOK_HEADERS",
    }
    settings = set(dotenv_values(ENV_TEMPLATE_PATH, interpolate=False))
    settings.update(CA_BUNDLE_ENV_VARS)
    lines = ["AniWorld startup environment"]
    for key in sorted(settings):
        value = os.getenv(key, "")
        if value and key in sensitive_settings:
            display = "XXXXXXXX"
        else:
            display = repr(value) if value else ""
        lines.append(f"{key}={display}")
    print("\n".join(lines), file=sys.stderr)


# =========================
# Handlers
# =========================
def version_text():
    installed = VERSION or "unknown"
    banner = f"AniWorld-Downloader v.{installed}"
    line = "-" * (len(banner) + 4)
    return Rf""" {"_" * (len(banner) + 4)}
< {banner} >
 {line}
    \   ^__^
     \  (oo)\_______
        (__)\       )\/\
            ||----w |
            ||     ||

Run "aniworld --check-update" to look for a newer release."""


def handle_version():
    print(version_text())
    return EXIT_OK


def handle_examples():
    print(EXAMPLES)
    return EXIT_OK


def handle_check_update():
    check = check_for_update()
    installed = check.installed or "unknown"
    if check.error or not check.latest:
        reason = check.error or "no release found"
        if reason == "Not Found":
            reason = "no published release found (or the repository is private)"
        msg.error(
            f"Could not check for updates: {reason}",
            hint=f"Releases: {check.url}",
        )
        return EXIT_FAILURE
    if check.update_available:
        msg.result(
            f"Update available: v.{check.latest} (installed: v.{installed})\n"
            f"Download: {check.url}"
        )
    else:
        msg.result(
            f"You are on the latest release (installed: v.{installed}, "
            f"latest: v.{check.latest})."
        )
    return EXIT_OK


def handle_setup_ublock():
    from .autodeps import install_ublock_lite

    extension = install_ublock_lite()
    if extension is None:
        raise CliError(
            "uBlock Origin Lite is unavailable.",
            hint="Check the log and ANIWORLD_NO_AUTO_INSTALL. " + msg.log_hint(),
        )
    print(f"[READY] uBlock Origin Lite at {extension}", flush=True)
    return EXIT_OK


def anime4k(mode):
    """Install or remove the Anime4K mpv shaders (loaded on first use)."""
    from .anime4k import anime4k as configure

    return configure(mode)


def handle_anime4k(args):
    mode = args.anime4k.lower()
    logger.debug(f"Anime4K mode set to: {mode}")
    try:
        anime4k(mode)
    except (OSError, ValueError) as exc:
        raise CliError(f"--anime4k: {exc}", code=EXIT_USAGE) from exc


def read_episode_file(path):
    """URLs from an episode file: one per line, # comment lines and blanks skipped."""
    file_path = Path(os.path.expanduser(path))
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise CliError(f"Episode file not found: {file_path}", EXIT_USAGE) from None
    except UnicodeDecodeError as exc:
        raise CliError(
            f"Episode file is not UTF-8 text: {file_path} ({exc.reason})", EXIT_USAGE
        ) from None
    except OSError as exc:
        raise CliError(
            f"Could not read episode file {file_path}: {exc}", EXIT_USAGE
        ) from None
    urls = []
    for line in text.splitlines():
        entry = line.strip()
        if entry and not entry.startswith("#"):
            urls.append(entry)
    if not urls:
        raise CliError(f"Episode file contains no URLs: {file_path}", EXIT_USAGE)
    logger.debug(f"Loaded {len(urls)} URLs from {file_path}")
    return urls


def provider_url_extractor(provider):
    from .extractors import provider_functions

    extractor = provider_functions.get(f"get_direct_link_from_{provider.lower()}")
    if extractor is None:
        raise CliError(f"--provider-url is not supported for {provider}", EXIT_USAGE)
    return extractor


def free_output_path(folder, name="input.mkv"):
    """``input.mkv``, or ``input-2.mkv``, ... when the name is taken."""
    candidate = Path(folder) / name
    stem, suffix = candidate.stem, candidate.suffix
    number = 2
    while candidate.exists():
        candidate = candidate.with_name(f"{stem}-{number}{suffix}")
        number += 1
    return candidate


def handle_provider_url(args, extractor):
    import ffmpeg

    from .config import PROVIDER_HEADERS_D
    from .models.common.paths import resolve_download_path

    provider_key = args.provider
    if args.dry_run:
        target = free_output_path(resolve_download_path())
        msg.result(f"Would save {args.provider_url} ({provider_key}) to {target}")
        return EXIT_OK

    headers = PROVIDER_HEADERS_D.get(provider_key, {})
    input_options = {}
    if headers:
        input_options["headers"] = "".join(f"{k}: {v}\r\n" for k, v in headers.items())

    try:
        direct_link = extractor(args.provider_url)
        if not isinstance(direct_link, str) or not direct_link.strip():
            raise ValueError("the provider returned no stream URL")
    except Exception as exc:
        logger.error("Could not resolve a stream from %s: %s", provider_key, exc)
        return EXIT_FAILURE

    download_dir = resolve_download_path()
    download_dir.mkdir(parents=True, exist_ok=True)
    output_path = free_output_path(download_dir)

    if provider_key == "Vidara" and ".m3u8" in direct_link.split("?", 1)[0].lower():
        from .models.common.common import download_provider_hls

        if download_provider_hls(direct_link, headers, output_path):
            msg.success(f"Saved {output_path}")
            return EXIT_OK

    # -n: never overwrite and never wait for an overwrite question; -nostdin
    # keeps ffmpeg from reading the terminal. Both are global options that
    # ffmpeg accepts in front of the output file.
    (
        ffmpeg.input(direct_link, **input_options)
        .output(str(output_path), c="copy", f="matroska", nostdin=None, n=None)
        .run()
    )
    msg.success(f"Saved {output_path}")
    return EXIT_OK


def run_setup_actions(args, parser=None):
    """Run everything that happens before episodes are processed.

    Returns an exit code when the command is complete (``--examples``,
    ``--provider-url``, ...), otherwise None. Expected problems raise
    CliError.
    """
    if args.examples:
        return handle_examples()
    if args.version:
        return handle_version()
    if args.check_update:
        return handle_check_update()
    if args.setup_ublock:
        return handle_setup_ublock()

    # From here on the configuration (.env) is needed.
    from . import config  # noqa: F401

    extractor = None
    if args.provider_url is not None:
        extractor = provider_url_extractor(args.provider)

    apply_args_to_env(args)

    if os.getenv("ANIWORLD_DEBUG_MODE") == "1" and (
        not args.web_ui or os.getenv("WERKZEUG_RUN_MAIN") != "true"
    ):
        _print_startup_environment()

    if args.anime4k:
        handle_anime4k(args)

    if args.episode_file:
        args.url.extend(read_episode_file(args.episode_file))

    if extractor is not None:
        return handle_provider_url(args, extractor)
    return None


def configure_output(args):
    """Apply --debug/--quiet/--verbose to the log and the console messages."""
    from .logger import configure_console

    debug = bool(args.debug) or os.getenv("ANIWORLD_DEBUG_MODE") == "1"
    configure_console(debug=debug, quiet=args.quiet, verbose=args.verbose)
    msg.set_verbosity(quiet=args.quiet, verbose=args.verbose or debug)


def parse_args(argv=None):
    """Parse the command line and run the setup actions (compatibility API).

    Exits like the old implementation did: status 0 after a finished action
    such as --examples, 1 or 2 on errors. Returns the namespace otherwise.
    """
    parser = build_parser()
    args = parse_cli(argv, parser)
    configure_output(args)
    for warning in ineffective_flag_warnings(args):
        msg.warn(warning)
    try:
        code = run_setup_actions(args, parser)
    except CliError as exc:
        if exc.code == EXIT_USAGE:
            parser.print_usage(sys.stderr)
            print(f"{parser.prog}: error: {exc}", file=sys.stderr)
        else:
            msg.error(str(exc), hint=exc.hint)
        raise SystemExit(exc.code) from None
    except KeyboardInterrupt:
        raise SystemExit(EXIT_CANCELLED) from None
    if code is not None:
        raise SystemExit(code)
    return args
