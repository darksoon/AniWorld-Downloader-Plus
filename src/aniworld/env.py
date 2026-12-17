import os
import re
import shutil
import tempfile
import threading
from contextlib import contextmanager
from io import StringIO
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

# Match dotenv assignments with or without the optional export prefix.
ENV_LINE_RE = re.compile(r"^[ \t]*(?:export[ \t]+)?([^#\n=]+?)=(.*)$")
ENV_TEMPLATE_PATH = Path(__file__).resolve().with_name(".env.example")
CA_BUNDLE_ENV_VARS = ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_FILE")
# Old setting names that merge_env migrates and then drops.
LEGACY_ENV_KEYS = {"MANGAFIRE_FORMAT": "ANIWORLD_MANGAFIRE_FORMAT"}
UNKNOWN_KEYS_HEADER = "# Settings not in the template, kept as they were"
# Characters some readers treat as a line end (str.splitlines does), plus NUL.
# A value holding one could smuggle a second KEY=VALUE line into the .env.
ENV_FORBIDDEN_CHARS = frozenset("\n\r\x00\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")
ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$", re.ASCII)


class EnvValueError(ValueError):
    """A key or value the .env cannot hold safely."""


def check_env_entry(key: str, value: str) -> None:
    """Raise EnvValueError unless KEY=value fits on one .env line."""
    if not isinstance(key, str) or not ENV_KEY_RE.match(key):
        raise EnvValueError(f"'{key}' is not a valid setting name")
    if not isinstance(value, str):
        raise EnvValueError(f"{key}: the value must be text")
    bad = next((ch for ch in value if ch in ENV_FORBIDDEN_CHARS), None)
    if bad is not None:
        raise EnvValueError(
            f"{key}: the value has to fit on one line (it contains U+{ord(bad):04X})"
        )


def _env_lines(text: str) -> list[str]:
    """Lines of a .env, split on \\n only (not on U+2028 and friends)."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


_thread_locks = {}
_thread_locks_guard = threading.Lock()
# Read-only commands (doctor, config show, search) set this before config is
# imported: the .env is then read and merged in memory, nothing is written.
_read_only = {"on": False}


def set_read_only(on: bool = True) -> None:
    """Load settings without creating or rewriting the .env (or its lock)."""
    _read_only["on"] = bool(on)


def is_read_only() -> bool:
    return _read_only["on"]


def _thread_lock(path: Path):
    key = os.path.normcase(os.path.abspath(path))
    with _thread_locks_guard:
        return _thread_locks.setdefault(key, threading.RLock())


@contextmanager
def env_file_lock(env_path: Path):
    """Serialise read-modify-write cycles on one .env file.

    Threads of this process wait on a lock per file, other processes (the web
    UI, a CLI run started next to it) on an OS lock of the sidecar file
    ``.env.lock``. On systems without fcntl/msvcrt only the thread lock is
    used.
    """
    env_path = Path(env_path)
    lock_path = env_path.with_name(env_path.name + ".lock")
    with _thread_lock(env_path):
        handle = None
        try:
            env_path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(lock_path, "a+b")  # noqa: SIM115 (closed below)
        except OSError:
            handle = None
        if handle is None:
            yield
            return
        try:
            _os_lock(handle)
            try:
                yield
            finally:
                _os_unlock(handle)
        finally:
            handle.close()


def _os_lock(handle):
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is not None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        return
    try:
        import msvcrt
    except ImportError:
        return
    handle.seek(0)
    while True:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            return
        except OSError:
            # LK_LOCK gives up after ~10 seconds; keep waiting.
            continue


def _os_unlock(handle):
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is not None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return
    try:
        import msvcrt
    except ImportError:
        return
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


def _write_env_text(env_path: Path, text: str) -> bool:
    """Atomically replace the file with ``text``; skip when nothing changes.

    Returns True when the file was written. The new file is private (0600):
    it holds tokens and passwords.
    """
    data = text.encode("utf-8")
    if env_path.is_symlink():
        # Replace the file the link points to, not the link itself.
        env_path = env_path.resolve()
    try:
        if env_path.read_bytes() == data:
            _make_private(env_path)
            return False
    except OSError:
        pass
    try:
        owner = env_path.stat()
    except OSError:
        owner = None
    env_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{env_path.name}.", suffix=".tmp", dir=env_path.parent
    )
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            os.chmod(tmp_name, 0o600)
            if owner is not None and hasattr(os, "chown"):
                os.chown(tmp_name, owner.st_uid, owner.st_gid)
        except OSError:
            pass
        os.replace(tmp_name, env_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return True


def _make_private(path: Path) -> None:
    """chmod 0600 when group or others can read the file."""
    try:
        if path.stat().st_mode & 0o077:
            os.chmod(path, 0o600)
    except OSError:
        pass


def _read_env_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # Older versions wrote this file using the system's text encoding.
        return path.read_text(encoding="locale")


def resolve_env_directory(name: str, default: Path) -> Path:
    """Use an absolute environment directory, otherwise its platform default."""
    value = os.environ.get(name, "")
    if value.strip():
        path = Path(value)
        if path.is_absolute():
            return path
    return default


def resolve_app_dir(default_dir: Path | None = None) -> Path:
    """The app directory, found without creating or writing anything.

    ANIWORLD_INSTALL_FOLDER from the environment wins, then the one stored in
    the default .env, then the default directory itself.
    """
    default_dir = Path(default_dir or Path.home() / ".aniworld").expanduser().resolve()
    default_env_path = default_dir / ".env"

    configured_dir = os.environ.get("ANIWORLD_INSTALL_FOLDER")
    if configured_dir is None and default_env_path.exists():
        try:
            configured_dir = dotenv_values(
                stream=StringIO(_read_env_file(default_env_path))
            ).get("ANIWORLD_INSTALL_FOLDER")
        except OSError:
            configured_dir = None
    if configured_dir is not None and not configured_dir.strip():
        configured_dir = None

    app_dir = Path(configured_dir or default_dir).expanduser()
    if not app_dir.is_absolute():
        app_dir = Path.home() / app_dir
    return app_dir.resolve()


def read_env_values(env_path: Path) -> dict:
    """KEY -> value of a .env file without loading it; {} when unreadable."""
    try:
        text = _read_env_file(Path(env_path))
    except OSError:
        return {}
    values = dotenv_values(stream=StringIO(text), interpolate=False)
    return {k: v for k, v in values.items() if v is not None}


def initialize_app_env(example_path: Path, default_dir: Path) -> Path:
    """Resolve the app directory and load its .env file.

    The default .env doubles as the pointer to a relocated app directory. On
    first relocation, copy the existing file so user settings move with it.
    """
    default_dir = Path(default_dir).expanduser().resolve()
    default_env_path = default_dir / ".env"
    app_dir = resolve_app_dir(default_dir)

    env_path = app_dir / ".env"
    if is_read_only():
        if not env_path.exists() and default_env_path.exists():
            env_path = default_env_path
        _load_merged(example_path, env_path)
        return app_dir
    if (
        env_path != default_env_path
        and not env_path.exists()
        and default_env_path.exists()
    ):
        app_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(default_env_path, env_path)

    merge_env(example_path, env_path)
    return app_dir


def _load_merged(example_path: Path, env_path: Path):
    """What merge_env would load, without touching the file."""
    try:
        current = _read_env_file(env_path) if env_path.exists() else ""
    except OSError:
        current = ""
    example_path = Path(example_path)
    if example_path.exists():
        text = _merged_env_text(example_path.read_text(encoding="utf-8"), current)
    else:
        text = current
    load_dotenv(stream=StringIO(text))


def merge_env(example_path: Path, env_path: Path):
    """Bring the .env up to date with the template and load it.

    Template order and comments win; the user's values are kept, and keys the
    template does not know are kept at the end. The file is only rewritten
    when that changes its content.
    """
    example_path = Path(example_path).expanduser()
    env_path = Path(env_path).expanduser()
    if not example_path.exists():
        if env_path.exists():
            load_dotenv(stream=StringIO(_read_env_file(env_path)))
        return

    with env_file_lock(env_path):
        current = _read_env_file(env_path) if env_path.exists() else None
        merged = _merged_env_text(
            example_path.read_text(encoding="utf-8"), current or ""
        )
        _write_env_text(env_path, merged)

    # Load the merged env file
    load_dotenv(stream=StringIO(merged))


def _merged_env_text(example_text: str, current_text: str) -> str:
    example_lines = _env_lines(example_text)

    # Load existing values from old env, in file order (last one wins)
    existing_values = {}
    for line in _env_lines(current_text):
        m = ENV_LINE_RE.match(line)
        if m:
            existing_values[m.group(1).strip()] = m.group(2).strip()

    # Preserve existing preferences when upgrading a setting name.
    for old_key, new_key in LEGACY_ENV_KEYS.items():
        if old_key in existing_values:
            existing_values.setdefault(new_key, existing_values[old_key])

    merged_lines = []
    template_keys = set()
    for line in example_lines:
        m = ENV_LINE_RE.match(line)
        if not m:
            # keep comments, blank lines, formatting exactly
            merged_lines.append(line)
            continue

        key = m.group(1).strip()
        template_keys.add(key)
        default_value = m.group(2)

        # replace value if user has one
        if key in existing_values:
            merged_lines.append(f"{key}={existing_values[key]}")
        else:
            merged_lines.append(f"{key}={default_value}")

    # Keys outside the template (CA bundle paths, settings of newer or older
    # versions, the user's own additions) must survive the merge.
    unknown = [
        key
        for key in existing_values
        if key not in template_keys and key not in LEGACY_ENV_KEYS
    ]
    if unknown:
        merged_lines.append("")
        merged_lines.append(UNKNOWN_KEYS_HEADER)
        for key in unknown:
            merged_lines.append(f"{key}={existing_values[key]}")

    return "\n".join(merged_lines) + "\n"


def quote_env_value(value: str) -> str:
    """Quote a value so python-dotenv reads back exactly this text.

    Single quotes keep spaces, "#" and double quotes as they are, and
    backslashes and single quotes are escaped, the two escapes python-dotenv
    undoes inside them. "${...}" cannot be protected this way, python-dotenv
    expands it even inside single quotes, so callers have to refuse it.
    """
    if value == "":
        return ""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def persist_env_values(env_path: Path, updates: dict):
    """Write specific KEY=VALUE pairs into the .env file, preserving the rest.

    Only the given keys are touched: existing lines (comments, other keys,
    formatting) are kept as-is, matching keys are rewritten in place, and any
    missing keys are appended at the end. The update runs under the same file
    lock as merge_env and replaces the file atomically, so a web UI save and
    a CLI start at the same moment cannot lose each other's changes.

    Raises EnvValueError (a ValueError) for a key or value that does not fit
    on one line, before anything is written.
    """
    env_path = Path(env_path).expanduser()
    for key, value in updates.items():
        check_env_entry(key, value)
    with env_file_lock(env_path):
        lines = _env_lines(_read_env_file(env_path)) if env_path.exists() else []

        remaining = dict(updates)
        out = []
        for line in lines:
            m = ENV_LINE_RE.match(line)
            key = m.group(1).strip() if m else None
            if key in updates:
                out.append(f"{key}={updates[key]}")
                remaining.pop(key, None)
            else:
                out.append(line)

        for key, value in remaining.items():
            out.append(f"{key}={value}")

        return _write_env_text(env_path, "\n".join(out) + "\n")
