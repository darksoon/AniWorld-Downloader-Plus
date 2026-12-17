"""The one place the classic CLI prints messages meant for people.

Everything user-facing goes through info/success/warn/error/detail, so the look
can be changed here in one go. Colours are only used on a terminal and never
when NO_COLOR is set (https://no-color.org). --quiet hides everything except
errors and result summaries, --verbose adds detail() lines.
"""

import os
import sys

_state = {"quiet": False, "verbose": False}

_STYLES = {
    "error": "\033[31m",
    "warn": "\033[33m",
    "success": "\033[32m",
    "detail": "\033[2m",
}
_RESET = "\033[0m"


def set_verbosity(quiet=False, verbose=False):
    _state["quiet"] = bool(quiet)
    _state["verbose"] = bool(verbose) and not quiet


def is_quiet():
    return _state["quiet"]


def is_verbose():
    return _state["verbose"]


def color_enabled(stream=None):
    """True when ANSI colours are wanted on this stream."""
    stream = stream if stream is not None else sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def _paint(text, style, stream):
    code = _STYLES.get(style)
    if not code or not color_enabled(stream):
        return text
    return f"{code}{text}{_RESET}"


def _write(text, stream):
    try:
        print(text, file=stream, flush=True)
    except (BrokenPipeError, ValueError):
        pass


def info(message):
    """Normal progress output, on stdout; hidden by --quiet."""
    if not _state["quiet"]:
        _write(message, sys.stdout)


def result(message):
    """Result output (summaries, dry-run plans); shown even with --quiet."""
    _write(message, sys.stdout)


def success(message):
    if not _state["quiet"]:
        _write(_paint(message, "success", sys.stdout), sys.stdout)


def detail(message):
    """Extra lines only shown with --verbose."""
    if _state["verbose"]:
        _write(_paint(message, "detail", sys.stdout), sys.stdout)


def warn(message):
    if not _state["quiet"]:
        _write(_paint(f"Warning: {message}", "warn", sys.stderr), sys.stderr)


def error(message, hint=None):
    """An error line on stderr, optionally followed by a hint line."""
    _write(_paint(f"Error: {message}", "error", sys.stderr), sys.stderr)
    if hint:
        _write(hint, sys.stderr)


def log_hint():
    """Where to look for details, for the end of an error message."""
    from .logger import log_file_path

    return f"Details are in the log file: {log_file_path()}"
