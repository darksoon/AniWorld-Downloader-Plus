"""The parser for the new command tree and the dispatcher.

Exit codes, the same for every command:
  0  ok
  1  a problem was found or the action failed
  2  usage error (bad arguments, a confirmation that was not given)
  3  the web UI is not reachable
"""

from __future__ import annotations

import argparse
import sys

from ..client import ApiError, Client, ServerUnreachable

EXIT_OK = 0
EXIT_PROBLEM = 1
EXIT_USAGE = 2
EXIT_UNREACHABLE = 3


class UsageError(Exception):
    """Wrong arguments found after parsing; exit 2."""


class Abort(Exception):
    """Stop with a message and an exit code."""

    def __init__(self, message, code=EXIT_PROBLEM, hint=None):
        super().__init__(message)
        self.code = code
        self.hint = hint


class Context:
    """What a command handler gets: its arguments, the output and the client."""

    def __init__(self, args, output, client_factory=None):
        self.args = args
        self.out = output
        self._client = None
        self._client_factory = client_factory

    @property
    def client(self) -> Client:
        if self._client is None:
            if self._client_factory:
                self._client = self._client_factory(self.args)
            else:
                self._client = Client(
                    getattr(self.args, "server", None),
                    getattr(self.args, "api_key", None),
                )
        return self._client

    @property
    def json(self) -> bool:
        return bool(getattr(self.args, "json", False))

    @property
    def yes(self) -> bool:
        return bool(getattr(self.args, "yes", False))

    def confirm(self, question) -> bool:
        """True when --yes was given or the user said yes on the terminal."""
        if self.yes:
            return True
        if not sys.stdin.isatty():
            raise Abort(
                f"{question.rstrip('?')}: needs confirmation",
                EXIT_USAGE,
                "Run it in a terminal or add --yes.",
            )
        return self.out.confirm(question)


class _Parser(argparse.ArgumentParser):
    """Exit 2 with a short message on usage errors, like argparse, but
    without printing the whole usage block for nested commands."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def _common_options(suppress: bool):
    """--json and friends, accepted before and after the command word."""
    default = argparse.SUPPRESS if suppress else None
    flag_default = argparse.SUPPRESS if suppress else False
    common = argparse.ArgumentParser(add_help=False)
    group = common.add_argument_group("common options")
    group.add_argument(
        "--json",
        action="store_true",
        default=flag_default,
        help="machine-readable output, no styling",
    )
    group.add_argument(
        "--plain",
        action="store_true",
        default=flag_default,
        help="no colours or unicode (automatic when piped)",
    )
    group.add_argument(
        "--no-color",
        action="store_true",
        default=flag_default,
        help="no colours (also NO_COLOR=1)",
    )
    group.add_argument(
        "--server",
        metavar="URL",
        default=default,
        help="web UI address (ANIWORLD_SERVER, default http://127.0.0.1:8080)",
    )
    group.add_argument(
        "--api-key",
        metavar="KEY",
        default=default,
        help="API key, sent as X-API-Key (ANIWORLD_API_KEY)",
    )
    group.add_argument(
        "-y",
        "--yes",
        action="store_true",
        default=flag_default,
        help="do not ask before destructive actions",
    )
    return common


def build_parser():
    from . import (
        autosync,
        completion,
        config,
        doctor,
        history,
        library,
        queue,
        search,
        version,
    )

    parser = _Parser(
        prog="aniworld",
        description=(
            "AniWorld-Downloader Plus commands. Most of them talk to the running "
            "web UI, so downloads go through its queue, pause window and history."
        ),
        epilog='The classic CLI still works: "aniworld URL", "aniworld -w", '
        '"aniworld --help".',
        parents=[_common_options(False)],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True
    common = _common_options(True)

    def add(name, help_text, **kwargs):
        return sub.add_parser(
            name,
            help=help_text,
            description=kwargs.pop(
                "description", help_text[:1].upper() + help_text[1:]
            ),
            parents=[common],
            formatter_class=argparse.RawDescriptionHelpFormatter,
            allow_abbrev=False,
            **kwargs,
        )

    for module in (
        queue,
        library,
        history,
        autosync,
        search,
        doctor,
        config,
        version,
        completion,
    ):
        module.register(add, common)
    return parser


def make_output(args, **kwargs):
    from ..ui import Output

    return Output(
        json_mode=bool(getattr(args, "json", False)),
        plain=True if getattr(args, "plain", False) else None,
        no_color=bool(getattr(args, "no_color", False)),
        **kwargs,
    )


def run(argv, *, output=None, client_factory=None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    out = output or make_output(args)
    if output is not None:
        out.json_mode = bool(getattr(args, "json", False)) or out.json_mode
    ctx = Context(args, out, client_factory)
    handler = getattr(args, "handler", None)
    if handler is None:  # a group without its action, e.g. "aniworld queue window"
        parser.parse_args([*argv, "--help"])
        return EXIT_USAGE
    try:
        code = handler(ctx)
    except KeyboardInterrupt:
        out.print("")
        return 130
    except ServerUnreachable as exc:
        server = exc.server
        out.error(
            f"The web UI at {server} is not reachable ({exc.reason or 'no answer'}).",
            "Start it with 'aniworld -w', or point --server / ANIWORLD_SERVER at it.",
        )
        return EXIT_UNREACHABLE
    except ApiError as exc:
        hint = None
        if exc.status in (401, 403):
            hint = (
                "Create a key in the web UI (Settings > API keys) and pass --api-key."
            )
        out.error(exc.message, hint)
        return EXIT_PROBLEM
    except UsageError as exc:
        out.error(str(exc))
        return EXIT_USAGE
    except Abort as exc:
        out.error(str(exc), exc.hint)
        return exc.code
    return EXIT_OK if code is None else code
