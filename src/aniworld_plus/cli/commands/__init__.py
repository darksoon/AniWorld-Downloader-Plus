"""The parser for the new command tree and the dispatcher.

Exit codes, the same for every command:
  0  ok
  1  a problem was found or the action failed
  2  usage error (bad arguments, a confirmation that was not given)
  3  the web UI is not reachable
"""

from __future__ import annotations

import argparse
import os
import sys

from ..client import (
    ApiError,
    Client,
    InvalidServer,
    ServerUnreachable,
    redact,
    resolve_connection,
)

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
        self._connection = None
        self._client_factory = client_factory

    @property
    def connection(self) -> dict:
        """Server and key with where each came from (flag, environment, .env)."""
        if self._connection is None:
            self._connection = resolve_connection(
                getattr(self.args, "server", None),
                getattr(self.args, "api_key", None),
            )
        return self._connection

    @property
    def client(self) -> Client:
        if self._client is None:
            if self._client_factory:
                self._client = self._client_factory(self.args)
            else:
                connection = self.connection
                try:
                    self._client = Client(connection["server"], connection["api_key"])
                except InvalidServer as exc:
                    source = {
                        "flag": "--server",
                        "environment": "ANIWORLD_SERVER",
                        ".env": "ANIWORLD_SERVER in the .env",
                    }.get(connection["server_source"], "the server address")
                    raise UsageError(
                        f"{source}: {exc} ({redact(connection['server'])})"
                    ) from None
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

    def declined(self, message) -> int:
        """Report a confirmation the user said no to; exit 2."""
        if self.json:
            self.out.json({"ok": False, "declined": True, "error": message})
        else:
            self.out.warn(message)
        return EXIT_USAGE


class Poller:
    """Repeated reads (--watch, --wait) that survive a short outage.

    A ServerUnreachable is retried with a growing pause and one line on
    stderr; after `attempts` failures in a row it is raised as usual.
    """

    def __init__(self, out, attempts=5, first_delay=1.0, max_delay=30.0, sleep=None):
        import time

        self.out = out
        self.attempts = attempts
        self.first_delay = first_delay
        self.max_delay = max_delay
        self.sleep = sleep or time.sleep
        self.failures = 0

    def call(self, fetch):
        while True:
            try:
                result = fetch()
            except ServerUnreachable as exc:
                self.failures += 1
                if self.failures > self.attempts:
                    raise
                delay = min(self.max_delay, self.first_delay * 2 ** (self.failures - 1))
                self.out.warn(
                    f"Connection lost ({exc.reason or 'no answer'}), retrying in "
                    f"{delay:g} s ({self.failures}/{self.attempts}) …"
                )
                self.sleep(delay)
                continue
            if self.failures:
                self.failures = 0
                self.out.info("Connection is back.")
            return result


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
        help="no colours, ASCII only (colours are off when piped)",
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
        prog="aniworldplus",
        description=(
            "AniWorld-Downloader Plus commands. Most of them talk to the running "
            "web UI, so downloads go through its queue, pause window and history."
        ),
        epilog='The classic CLI still works: "aniworld URL", "aniworldplus -w", '
        '"aniworldplus --help".',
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
    if handler is None:  # a group without its action, e.g. "aniworldplus queue window"
        parser.parse_args([*argv, "--help"])
        return EXIT_USAGE
    if client_factory is None:
        # Before the handler: a command that loads aniworld_plus.config copies the
        # .env into the environment, which would hide where a value came from.
        ctx.connection  # noqa: B018
    from ...env import is_read_only, set_read_only

    # Only "config set" may create or rewrite the .env; everything else reads.
    was_read_only = is_read_only()
    set_read_only(not getattr(args, "writes_env", False))
    try:
        return _call(handler, ctx, out)
    finally:
        set_read_only(was_read_only)


def _call(handler, ctx, out) -> int:
    try:
        code = handler(ctx)
    except KeyboardInterrupt:
        out.print("")
        return 130
    except BrokenPipeError:
        # "aniworldplus config show | head -1": the reader is gone, that is fine.
        _silence_stdout(out.file)
        return EXIT_OK
    except ServerUnreachable as exc:
        server = redact(exc.server)
        out.error(
            f"The web UI at {server} is not reachable ({exc.reason or 'no answer'}).",
            "Start it with 'aniworldplus -w', or point --server / ANIWORLD_SERVER at it.",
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
    except Exception as exc:
        if os.environ.get("ANIWORLD_DEBUG_MODE") == "1":
            raise
        text = redact(str(exc).splitlines()[0] if str(exc) else "")[:200]
        out.error(
            f"Unexpected error: {type(exc).__name__}" + (f": {text}" if text else ""),
            "Run it again with ANIWORLD_DEBUG_MODE=1 to see the traceback.",
        )
        return EXIT_PROBLEM
    return EXIT_OK if code is None else code


def _silence_stdout(stream=None):
    """Point stdout at devnull so the exit flush cannot raise again."""
    if stream is not None and stream is not sys.stdout:
        return
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError, AttributeError):
        pass
