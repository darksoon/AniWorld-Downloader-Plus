"""Exceptions for expected CLI outcomes (no traceback, a clear exit code)."""

from .constants import EXIT_CANCELLED, EXIT_FAILURE


class CliError(Exception):
    """An expected problem: printed as one line, no traceback."""

    def __init__(self, message, code=EXIT_FAILURE, hint=None):
        super().__init__(message)
        self.code = code
        self.hint = hint


class OperationCancelled(Exception):
    """The user backed out (q, Esc, empty search, Ctrl-D): exit 130."""

    code = EXIT_CANCELLED
