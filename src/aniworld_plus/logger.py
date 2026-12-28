import contextlib
import logging
import os
import sys
import tempfile
from logging.handlers import RotatingFileHandler
from pathlib import Path

_global_logger = None

# ANSI color codes for console output
RESET = "\033[0m"

COLORS = {
    logging.DEBUG: "\033[36m",  # Cyan
    logging.INFO: "\033[32m",  # Green
    logging.WARNING: "\033[33m",  # Yellow
    logging.ERROR: "\033[31m",  # Red
    logging.CRITICAL: "\033[41m",  # Red background
}

TIME_COLOR = "\033[35m"  # Magenta
FUNC_COLOR = "\033[34m"  # Blue
MSG_COLOR = "\033[37m"  # White/Gray


class ColorFormatter(logging.Formatter):
    """Formatter for colored stdout logs."""

    def format(self, record):
        orig_levelname = record.levelname
        orig_msg = record.msg
        orig_args = record.args
        orig_func_info = getattr(record, "func_info", None)
        orig_message = getattr(record, "message", None)

        try:
            level_color = COLORS.get(record.levelno, RESET)
            record.levelname = f"{level_color}{record.levelname}{RESET}"

            cwd = os.getcwd()
            rel_path = os.path.relpath(record.pathname, cwd)
            record.func_info = (
                f"{FUNC_COLOR}{rel_path}:{record.lineno}:{record.funcName}{RESET}"
            )

            record.msg = f"{MSG_COLOR}{record.getMessage()}{RESET}"
            record.args = None

            formatted = super().format(record)

            # Color timestamp
            parts = formatted.split(" - ", 1)
            if len(parts) == 2:
                timestamp, rest = parts
                formatted = f"{TIME_COLOR}{timestamp}{RESET} - {rest}"

            return formatted
        finally:
            record.levelname = orig_levelname
            record.msg = orig_msg
            record.args = orig_args
            if orig_func_info is not None:
                record.func_info = orig_func_info
            elif hasattr(record, "func_info"):
                del record.func_info
            if orig_message is not None:
                record.message = orig_message
            elif hasattr(record, "message"):
                del record.message


class PlainFormatter(logging.Formatter):
    """Formatter for plain file logs (no color)."""

    def format(self, record):
        orig_func_info = getattr(record, "func_info", None)
        try:
            cwd = os.getcwd()
            rel_path = os.path.relpath(record.pathname, cwd)
            record.func_info = f"{rel_path}:{record.lineno}:{record.funcName}"
            return super().format(record)
        finally:
            if orig_func_info is not None:
                record.func_info = orig_func_info
            elif hasattr(record, "func_info"):
                del record.func_info


LOG_FILE_NAME = "aniworld.log"
CLI_LOG_FILE_NAME = "aniworld-cli.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3

LOG_FORMAT = "%(asctime)s - %(levelname)s - %(func_info)s - %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_log_state = {"dir": None, "name": LOG_FILE_NAME}
_file_handler = None
_console_handler = None


def _default_log_dir():
    """The app config dir as far as it is known without loading config.py."""
    value = os.environ.get("ANIWORLD_INSTALL_FOLDER", "")
    if value.strip() and Path(value).expanduser().is_absolute():
        return Path(value).expanduser()
    return Path.home() / ".aniworld"


def _fallback_log_path(name):
    try:
        uid = os.getuid()
    except AttributeError:
        uid = os.environ.get("USERNAME", "user")
    stem, dot, suffix = name.rpartition(".")
    return Path(tempfile.gettempdir()) / f"{stem}-{uid}{dot}{suffix}"


def log_file_path():
    """Where log records of this process go (or will go once one is written)."""
    if _file_handler is not None:
        return Path(_file_handler.baseFilename)
    return Path(_log_state["dir"] or _default_log_dir()) / _log_state["name"]


class AppLogFileHandler(RotatingFileHandler):
    """Appending, size-rotated log file that is only created on first use.

    Nothing is opened until a record is written, so ``aniworldplus --help`` does
    not create or touch a file. If the config dir cannot be written the log
    falls back to the temp dir, and if that fails too logging to file is
    skipped instead of breaking the program.
    """

    def __init__(self, path):
        super().__init__(
            path,
            mode="a",
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
            delay=True,
        )

    def retarget(self, path):
        path = os.path.abspath(path)
        if path == self.baseFilename:
            return
        self.acquire()
        try:
            if self.stream is not None:
                self.stream.close()
                self.stream = None
            self.baseFilename = path
        finally:
            self.release()

    def _open_private(self, shared=False):
        """Addresses in the log can hold tokens, so nobody else may read it.

        In a shared folder somebody else may have put a link or a file of their
        own in this place, neither is used.
        """
        no_links = getattr(os, "O_NOFOLLOW", 0) if shared else 0
        stream = open(  # noqa: SIM115 - the handler closes it
            self.baseFilename,
            self.mode,
            encoding=self.encoding,
            errors=self.errors,
            opener=lambda path, flags: os.open(path, flags | no_links, 0o600),
        )
        owner = os.fstat(stream.fileno()).st_uid
        if shared and hasattr(os, "getuid") and owner != os.getuid():
            stream.close()
            raise OSError("The log file belongs to somebody else")
        with contextlib.suppress(OSError, AttributeError):
            os.fchmod(stream.fileno(), 0o600)
        return stream

    def _open(self):
        target = Path(self.baseFilename)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            return self._open_private()
        except OSError:
            pass
        fallback = _fallback_log_path(target.name)
        try:
            self.baseFilename = str(fallback)
            return self._open_private(shared=True)
        except OSError:
            self.baseFilename = os.devnull
            # Rotation of os.devnull would fail, stop size checks.
            self.maxBytes = 0
            return open(os.devnull, "a", encoding="utf-8")


class _ConsoleHandler(logging.StreamHandler):
    """stderr handler that colours only a terminal and hides tracebacks.

    Tracebacks stay in the log file; on the console they are shown only in
    debug mode, so expected errors read as one line.
    """

    def __init__(self):
        super().__init__(sys.stderr)
        self._plain = PlainFormatter(LOG_FORMAT, datefmt=DATE_FORMAT)
        self._color = ColorFormatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    @property
    def stream(self):
        # Follow sys.stderr when it is swapped (pytest, redirections).
        return sys.stderr

    @stream.setter
    def stream(self, _value):
        pass

    def format(self, record):
        from .console_messages import color_enabled

        formatter = self._color if color_enabled(sys.stderr) else self._plain
        if record.exc_info and os.getenv("ANIWORLD_DEBUG_MODE") != "1":
            saved = record.exc_info, record.exc_text, record.stack_info
            record.exc_info = record.exc_text = record.stack_info = None
            try:
                return formatter.format(record)
            finally:
                record.exc_info, record.exc_text, record.stack_info = saved
        return formatter.format(record)


def set_log_directory(directory):
    """Point the log file at the app config dir once config.py resolved it."""
    _log_state["dir"] = Path(directory) if directory else None
    if _file_handler is not None:
        _file_handler.retarget(log_file_path_for(_log_state["name"]))


def log_file_path_for(name):
    return Path(_log_state["dir"] or _default_log_dir()) / name


def use_log_file(name):
    """Choose the file name, e.g. a separate one for short CLI runs."""
    _log_state["name"] = name
    if _file_handler is not None:
        _file_handler.retarget(log_file_path_for(name))


def configure_console(debug=False, quiet=False, verbose=False):
    """Set how much of the log reaches the terminal (and the file)."""
    logger = get_logger()
    if debug:
        os.environ["ANIWORLD_DEBUG_MODE"] = "1"
        console_level = logging.DEBUG
    elif quiet:
        console_level = logging.ERROR
    elif verbose:
        console_level = logging.INFO
    else:
        console_level = logging.WARNING
    if _console_handler is not None:
        _console_handler.setLevel(console_level)
    if _file_handler is not None:
        _file_handler.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    if debug:
        logging.getLogger().setLevel(logging.DEBUG)


def log_exception_to_file(message):
    """Record the current exception with its traceback in the log file only."""
    logger = get_logger()
    if _file_handler is None:
        return
    record = logger.makeRecord(
        logger.name,
        logging.ERROR,
        "(unknown file)",
        0,
        message,
        None,
        sys.exc_info(),
    )
    try:
        _file_handler.handle(record)
    except Exception:
        pass


def get_logger(name=__name__, level=None):
    """Return the app logger: file (all info) + stderr (warnings), set up once."""
    global _global_logger, _file_handler, _console_handler
    if _global_logger is None:
        _global_logger = logging.getLogger("aniworld")
        _global_logger.handlers.clear()
        _global_logger.propagate = False

        _file_handler = AppLogFileHandler(log_file_path())
        _file_handler.setFormatter(PlainFormatter(LOG_FORMAT, datefmt=DATE_FORMAT))
        debug = os.getenv("ANIWORLD_DEBUG_MODE", "0") == "1"
        _file_handler.setLevel(logging.DEBUG if debug else logging.INFO)
        _global_logger.addHandler(_file_handler)

        _console_handler = _ConsoleHandler()
        _console_handler.setLevel(logging.DEBUG if debug else logging.WARNING)
        _global_logger.addHandler(_console_handler)

        _global_logger.setLevel(level or (logging.DEBUG if debug else logging.INFO))

        # Reduce noise from urllib3
        logging.getLogger("urllib3").setLevel(logging.WARNING)
        logging.getLogger("urllib3.connectionpool").setLevel(logging.ERROR)
        logging.getLogger("waitress.queue").setLevel(logging.ERROR)

    return _global_logger
