import getpass
import glob
import hashlib
import os
import platform
import queue
import re
import shlex
import subprocess
import sys
import threading
import time
from collections import deque
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

import ffmpeg
import niquests

from ...autodeps import DependencyManager
from ...extractors.common import ProviderUnavailable
from . import align
from .http import PlayerLinkGone, PlayerVerificationTimeout
from .numbering import EPISODE_URL_PREFIX
from .paths import (
    move_into_place,
    remove_staging_folder,
    staging_path,
    stream_language,
)

try:
    from ...autodeps import get_player_path, get_syncplay_path
    from ...config import (
        INVERSE_LANG_LABELS,
        LANG_CODE_MAP,
        LANG_KEY_MAP,
        NAMING_TEMPLATE,
        PROVIDER_HEADERS_D,
        PROVIDER_HEADERS_W,
        Audio,
        Subtitles,
        get_video_codec,
        is_sto_host,
        logger,
    )
except ImportError:
    from aniworld_plus.autodeps import get_player_path, get_syncplay_path
    from aniworld_plus.config import (
        INVERSE_LANG_LABELS,
        LANG_CODE_MAP,
        LANG_KEY_MAP,
        NAMING_TEMPLATE,
        PROVIDER_HEADERS_D,
        PROVIDER_HEADERS_W,
        Audio,
        Subtitles,
        get_video_codec,
        is_sto_host,
        logger,
    )

# Precompile regex for forbidden filename characters
FORBIDDEN_CHARS = re.compile(r'[<>:"/\\|?*]')

# Providers that already exhaust their own mirrors in one extractor call.
SINGLE_ATTEMPT_PROVIDERS = frozenset({"MoflixClick"})


_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def clean_title(title: str) -> str:
    """Clean a string to make it safe for use as a filename."""
    text = _CONTROL_CHARS.sub("", FORBIDDEN_CHARS.sub("", title)).strip()
    # "." and ".." would step out of the folder
    return "" if text.strip(".") == "" else text


def _naming_template_uses_resolution():
    template = os.getenv("ANIWORLD_NAMING_TEMPLATE", NAMING_TEMPLATE)
    return "{resolution}" in template or "%resolution%" in template


def _read_container_resolution(path):
    """Read one local video stream's height from FFmpeg's container output."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except OSError:
        return "unknown"
    streams = re.findall(
        r"^\s*Stream #.*Video:.*?\b\d{2,5}x(\d{2,5})\b",
        result.stderr or "",
        re.MULTILINE,
    )
    return f"{streams[0]}p" if len(streams) == 1 else "unknown"


def _reset_naming_cache(self):
    if getattr(self, "_mirror_source_url", None):
        return  # it stands in for another page and keeps that one's file name
    suffixes = (
        "__base_folder",
        "__folder_path",
        "__file_name",
        "__episode_path",
        "__is_downloaded",
    )
    for name in vars(self):
        if name.endswith(suffixes):
            setattr(self, name, None)


def _set_naming_resolution(self, resolution):
    self._resolution = resolution
    _reset_naming_cache(self)


def _prepare_resolution_naming(self):
    """Start with unknown, or reuse a matching previously downloaded file."""
    if not _naming_template_uses_resolution():
        return
    _set_naming_resolution(self, "unknown")
    if self._episode_path.exists():
        return

    marker = "__ANIWORLD_RESOLUTION__"
    _set_naming_resolution(self, marker)
    patterns = [self._episode_path, *getattr(self, "_legacy_episode_paths", ())]
    if getattr(self, "season_episode_number", None) is not None:
        from .naming import legacy_numbered_episode_paths, numbered_episode_path

        patterns.extend(
            numbered_episode_path(self, number, padding=padding)[1]
            for number in {self.episode_number, self.season_episode_number}
            for padding in (3, 2)
        )
        patterns.extend(path for _, path in legacy_numbered_episode_paths(self))
    candidates = {
        Path(path)
        for pattern in patterns
        for path in glob.glob(glob.escape(str(pattern)).replace(marker, "*"))
    }
    for candidate in candidates:
        resolution = _read_container_resolution(candidate)
        _set_naming_resolution(self, resolution)
        if self._episode_path == candidate:
            return
    _set_naming_resolution(self, "unknown")


def _finalize_resolution_naming(self):
    """Rename a finished local container using its unambiguous resolution."""
    if not _naming_template_uses_resolution():
        return
    old_path = self._episode_path
    variant = None
    if hasattr(self, "season_episode_number"):
        from .naming import numbered_episode_path

        numbers = dict.fromkeys((self.episode_number, self.season_episode_number))
        variant = next(
            (
                (number, padding, legacy_folders)
                for legacy_folders in (False, True)
                for number in numbers
                for padding in (3, 2)
                if numbered_episode_path(
                    self, number, padding=padding, legacy_folders=legacy_folders
                )[1]
                == old_path
            ),
            None,
        )
    _set_naming_resolution(self, _read_container_resolution(old_path))
    if variant is None:
        new_path = self._episode_path
    else:
        number, padding, legacy_folders = variant
        _, new_path = numbered_episode_path(
            self, number, padding=padding, legacy_folders=legacy_folders
        )
    if new_path != old_path:
        if new_path.exists():
            raise ValueError(f"Resolution output path already exists: {new_path}")
        new_path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(old_path, new_path)
        if getattr(self, "_mirror_source_url", None):
            # Its path was set from outside and is not worked out again
            setattr(self, f"_{type(self).__name__}__episode_path", new_path)


def _media_title(self):
    """Player label; a conflicting old file only has to stop downloads."""
    try:
        return self._file_name
    except ValueError:
        if not hasattr(self, "season_episode_number"):
            raise
        from .naming import numbered_episode_path
        from .numbering import season_episode_numbers_enabled

        number = (
            self.season_episode_number
            if season_episode_numbers_enabled()
            else self.episode_number
        )
        return numbered_episode_path(self, number)[1].stem


def _progress_file_name(self):
    """Hide post-processed resolution metadata from the live progress label."""
    name = self._file_name or ""
    resolution = str(getattr(self, "_resolution", "") or "")
    if not _naming_template_uses_resolution() or not resolution:
        return name
    index = name.rfind(resolution)
    if index < 0:
        return name
    start, end = index, index + len(resolution)
    separators = "._- "
    if start and name[start - 1] in separators:
        start -= 1
    elif end < len(name) and name[end] in separators:
        end += 1
    return name[:start] + name[end:]


def _quote_windows_cmd_arg(arg) -> str:
    """Quote one argument for safe cmd.exe copy/paste."""
    arg = str(arg)
    if not arg:
        return '""'

    escaped = ['"']
    backslashes = 0

    for char in arg:
        if char == "\\":
            backslashes += 1
            continue

        if char == '"':
            escaped.append("\\" * (backslashes * 2 + 1))
            escaped.append('"')
            backslashes = 0
            continue

        if backslashes:
            escaped.append("\\" * backslashes)
            backslashes = 0

        escaped.append(char)

    if backslashes:
        escaped.append("\\" * (backslashes * 2))

    escaped.append('"')
    return "".join(escaped)


def format_command_for_shell(cmd, windows: bool | None = None) -> str:
    """Format a subprocess argv list as a shell-safe copy/paste command."""
    if windows is None:
        windows = os.name == "nt"

    if windows:
        return " ".join(_quote_windows_cmd_arg(part) for part in cmd)

    return shlex.join([str(part) for part in cmd])


_ISO639_B_TO_T = {
    "ger": "deu",
    "fre": "fra",
    "dut": "nld",
    "cze": "ces",
    "chi": "zho",
    "gre": "ell",
    "per": "fas",
    "rum": "ron",
    "slo": "slk",
    "ice": "isl",
    "mac": "mkd",
    "may": "msa",
    "alb": "sqi",
    "arm": "hye",
    "baq": "eus",
    "bur": "mya",
    "geo": "kat",
    "tib": "bod",
    "wel": "cym",
}


def check_downloaded(episode_path):
    episode_path = Path(episode_path).expanduser()
    result = {
        "exists": False,
        "video_langs": set(),
        "audio_langs": set(),
    }

    if not episode_path.exists():
        return result

    result["exists"] = True

    try:
        probe = ffmpeg.probe(episode_path)
    except ffmpeg.Error:
        result["unreadable"] = True
        return result

    streams = probe.get("streams", [])

    for s in streams:
        lang = stream_language(s) or "und"
        lang = _ISO639_B_TO_T.get(lang, lang)  # mkvmerge writes "ger" for "deu"
        if s.get("codec_type") == "video":
            result["video_langs"].add(lang)
        elif s.get("codec_type") == "audio":
            result["audio_langs"].add(lang)

    return result


class ProviderData:
    """
    Container for provider URLs grouped by language settings.

    The internal structure is:

        dict[(Audio, Subtitles)][provider_name]

    Meaning:
    - The key is a tuple of (Audio, Subtitles)
    - The value is a dictionary mapping provider names to their URLs
    """

    def __init__(self, data):
        self._data = data

    def __str__(self):
        # return f"{self.__class__.__name__}({self._data!r})"
        lines = []

        for (audio, subtitles), providers in sorted(
            self._data.items(), key=lambda item: (item[0][0].value, item[0][1].value)
        ):
            header = f"{audio.value} audio"
            if subtitles != Subtitles.NONE:
                header += f" + {subtitles.value} subtitles"

            lines.append(header)

            for provider, url in providers.items():
                lines.append(f"  - {provider:<8} -> {url}")

            lines.append("")

        return "\n".join(lines).rstrip()

    def __repr__(self):
        return f"{self.__class__.__name__}({self._data!r})"

    # Accept a tuple directly
    def get(self, lang_tuple: tuple[Audio, Subtitles]):
        return self._data.get(lang_tuple, {})

    # Behave like a dictionary
    def __getitem__(self, lang_tuple: tuple[Audio, Subtitles]):
        return self._data[lang_tuple]


# -----------------------------------------------------------------------------
# Episode actions (moved from models/*/episode.py)
# -----------------------------------------------------------------------------


def _remove_empty_dirs(folder_path, base_folder, protected=None):
    """Remove folder_path and base_folder if they are empty directories.

    `protected` is never removed. With ANIWORLD_MOVIE_FOLDER=0 a movie's
    "folder" *is* the download root, and a failed download must not delete it.
    """
    try:
        protected = Path(protected).resolve() if protected else None
    except OSError:
        protected = None

    for candidate in (folder_path, base_folder):
        try:
            if not candidate.is_dir():
                continue
            if protected is not None and candidate.resolve() == protected:
                continue
            if not any(candidate.iterdir()):
                candidate.rmdir()
        except OSError:
            pass


def _remove_episode_dirs(self):
    _remove_empty_dirs(
        self._folder_path,
        self._base_folder,
        protected=getattr(self, "selected_path", None),
    )


def _cleanup_episode_download(self):
    """Remove partial files left by an interrupted or failed episode download."""
    for suffix in (
        ".temp_full.mkv",
        ".temp_dl.mp4",
        ".temp_audio.mkv",
        ".temp_video.mkv",
        ".temp_full.seg.ts",
        ".new.mkv",
        ".convert.mkv",
        ".convert.mp4",
    ):
        try:
            staging_path(self._episode_path, suffix).unlink(missing_ok=True)
        except OSError:
            pass

    try:
        from .hls import cleanup_temp_files

        for suffix in (".temp_full.mkv", ".temp_audio.mkv"):
            temp_path = staging_path(self._episode_path, suffix)
            cleanup_temp_files(temp_path.with_suffix(".hlswork"))
    except (ImportError, OSError):
        pass
    remove_staging_folder(self._episode_path)


def _reset_provider_resolution_cache(self):
    for attr in list(vars(self)):
        if attr.endswith(("__redirect_url", "__provider_url")):
            setattr(self, attr, None)
    clear_stream = getattr(self, "_clear_stream_url_cache", None)
    if clear_stream is not None:
        clear_stream()


def _set_selected_provider(self, provider_name):
    descriptor = getattr(type(self), "selected_provider", None)
    if isinstance(descriptor, property) and descriptor.fset is not None:
        descriptor.fset(self, provider_name)
        return
    if getattr(self, "selected_provider", None) == provider_name:
        return
    raise AttributeError("selected_provider cannot be updated for fallback handling")


def _get_provider_attempt_order(self):
    provider_order = []
    provider_method = getattr(self, "provider_attempt_order", None)
    if callable(provider_method):
        provider_order.extend(
            provider for provider in provider_method() if str(provider).strip()
        )

    if not provider_order:
        current_provider = getattr(self, "selected_provider", None)
        if current_provider:
            provider_order.append(current_provider)

    return tuple(dict.fromkeys(provider_order))


def _build_provider_failure_message(action_name, provider_errors):
    details = "; ".join(
        f"{provider}: {error}" for provider, error in provider_errors.items()
    )
    return f"{action_name} failed for all providers. {details}"


def _build_player_header_args(headers):
    # mpv parses --http-header-fields as a comma-separated list, so values
    # containing commas (User-Agent's "(KHTML, like Gecko)", Accept-Language's
    # "en-US,en;q=0.5") get split into malformed header lines and CDNs reply
    # with "400 Bad Request" (issue #200). Use the dedicated single-value
    # options where they exist and append the rest one at a time, which
    # bypasses list splitting entirely.
    args = []
    for key, value in headers.items():
        key_lower = key.lower()
        if key_lower == "user-agent":
            args.append(f"--user-agent={value}")
        elif key_lower == "referer":
            args.append(f"--referrer={value}")
        else:
            args.append(f"--http-header-fields-append={key}: {value}")
    return args


def _build_blocking_player_command(player_path, stream_url):
    player_name = os.path.basename(str(player_path)).lower()
    if player_name.startswith("iina"):
        return [player_path, "--keep-running", stream_url]
    return [player_path, stream_url]


def _resolve_stream_url_with_fallback(self, action_name):
    provider_errors = {}

    for provider_name in _get_provider_attempt_order(self):
        try:
            _set_selected_provider(self, provider_name)
            _reset_provider_resolution_cache(self)
            return self.stream_url, provider_name
        except (PlayerVerificationTimeout, DownloadCancelled):
            raise
        except Exception as exc:
            provider_errors[provider_name] = exc
            logger.warning(
                f"{action_name} setup failed for provider {provider_name}: {exc}"
            )

    if provider_errors:
        raise RuntimeError(
            _build_provider_failure_message(action_name, provider_errors)
        ) from list(provider_errors.values())[-1]

    raise RuntimeError(f"{action_name} failed: no providers available")


# Thread-safe global for current ffmpeg download progress (used by web UI)
_ffmpeg_progress_lock = threading.Lock()
_ffmpeg_progress = {
    "percent": 0.0,
    "time": "",
    "speed": "",
    "bandwidth": "",
    "active": False,
    # Raw numbers behind the size and time-left estimates on the queue card.
    # "bytes_total" is only set when the size is known for sure (HTTP
    # Content-Length); otherwise it is estimated from bytes_done and percent.
    "bytes_done": None,
    "bytes_total": None,
    "media_pos": None,
    "media_total": None,
    "speed_x": None,
    "started": None,
}

# Estimates swing wildly in the first moments of a file, so they stay hidden
# until this much of it is done and this many seconds have passed.
_ESTIMATE_MIN_FRACTION = 0.02
_ESTIMATE_MIN_SECONDS = 5.0


def estimate_total_bytes(bytes_done, fraction):
    """Projected size of the file being written, or None while unknowable.

    ``fraction`` is how much of the file is done (0..1), measured by media time
    for ffmpeg and by segments for HLS, so the result is an estimate.
    """
    if not bytes_done or bytes_done <= 0 or fraction is None:
        return None
    if fraction >= 1:
        return int(bytes_done)
    if fraction < _ESTIMATE_MIN_FRACTION:
        return None
    return int(bytes_done / fraction)


def estimate_remaining_seconds(
    fraction,
    elapsed,
    *,
    bytes_done=None,
    bytes_total=None,
    media_pos=None,
    media_total=None,
    speed_x=None,
):
    """Seconds left for the file being written, or None while unknowable.

    Uses, in this order: the exact size and the average byte rate so far (direct
    HTTP), the media time still to go divided by ffmpeg's speed multiplier, or
    the time spent so far scaled by the fraction still to do.
    """
    if elapsed is None or elapsed < _ESTIMATE_MIN_SECONDS:
        return None
    if bytes_total and bytes_done and bytes_done > 0:
        if bytes_done >= bytes_total:
            return 0
        rate = bytes_done / elapsed
        return round((bytes_total - bytes_done) / rate)
    if fraction is not None and fraction >= 1:
        return 0
    if (
        media_total
        and media_total > 0
        and media_pos is not None
        and speed_x
        and speed_x > 0
        and media_pos / media_total >= _ESTIMATE_MIN_FRACTION
    ):
        return round(max(media_total - media_pos, 0) / speed_x)
    if fraction is not None and fraction >= _ESTIMATE_MIN_FRACTION:
        return round(elapsed * (1 - fraction) / fraction)
    return None


def _parse_speed_multiplier(speed_str):
    """ffmpeg's "speed=1.8x" as 1.8; None for "N/A" or anything odd."""
    try:
        value = float(str(speed_str).strip().rstrip("xX"))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _progress_estimates(raw, now):
    """The fields the queue card reads, derived from the raw progress."""
    active = bool(raw.get("active"))
    started = raw.get("started")
    elapsed = (now - started) if active and started is not None else None
    fraction = (raw.get("percent") or 0) / 100
    bytes_done = raw.get("bytes_done") if active else None
    exact_total = raw.get("bytes_total") if active else None
    if exact_total:
        total, exact = int(exact_total), True
    else:
        total, exact = estimate_total_bytes(bytes_done, fraction), False
    eta = None
    if active:
        eta = estimate_remaining_seconds(
            fraction,
            elapsed,
            bytes_done=bytes_done,
            bytes_total=exact_total,
            media_pos=raw.get("media_pos"),
            media_total=raw.get("media_total"),
            speed_x=raw.get("speed_x"),
        )
    return {
        "bytes_done": int(bytes_done) if bytes_done else None,
        "bytes_total": total,
        "bytes_total_exact": exact and total is not None,
        "eta_seconds": eta,
        "elapsed_seconds": int(elapsed) if elapsed is not None else None,
    }


def get_ffmpeg_progress():
    """Return a snapshot of the current ffmpeg download progress.

    Besides the raw values it carries ``bytes_done``, ``bytes_total`` (exact
    when ``bytes_total_exact``, else projected) and ``eta_seconds`` for the
    file being written; each is None while it cannot be told honestly.
    """
    with _ffmpeg_progress_lock:
        raw = dict(_ffmpeg_progress)
    snapshot = {
        key: value
        for key, value in raw.items()
        if key not in ("started", "bytes_done", "bytes_total")
    }
    snapshot.update(_progress_estimates(raw, time.monotonic()))
    return snapshot


def _reset_ffmpeg_progress(active):
    with _ffmpeg_progress_lock:
        _ffmpeg_progress.update(
            percent=0.0,
            time="",
            speed="",
            bandwidth="",
            active=active,
            bytes_done=None,
            bytes_total=None,
            media_pos=None,
            media_total=None,
            speed_x=None,
            started=time.monotonic() if active else None,
        )


class RateMeter:
    """Transfer rate for the progress display, averaged over ten seconds.

    HLS segments arrive in bursts of several MB, so the rate between two
    progress lines jumps between zero and a multiple of the real speed.
    """

    WINDOW = 10.0
    SHORTEST = 1.0  # seconds before there is anything worth showing

    def __init__(self, start_bytes=None):
        self._samples = deque()
        if start_bytes is not None:
            self.add(start_bytes)

    def add(self, total_bytes, now=None):
        now = time.monotonic() if now is None else now
        self._samples.append((now, total_bytes))
        while len(self._samples) > 2 and now - self._samples[1][0] >= self.WINDOW:
            self._samples.popleft()

    def label(self):
        """ "N.N MB/s", or "" while there is too little to go by."""
        (start, first), (end, last) = self._samples[0], self._samples[-1]
        if end - start < self.SHORTEST:
            return ""
        rate = max(last - first, 0) / (end - start)
        return f"{rate / 1024 / 1024:.1f} MB/s"


def _parse_ffmpeg_time(time_str):
    """Parse ffmpeg time string (HH:MM:SS.xx) to seconds."""
    try:
        parts = time_str.split(":")
        if len(parts) == 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
    except (ValueError, IndexError):
        pass
    return 0.0


def _print_cli_progress(percent, time_str, speed_str, label=""):
    """Print a simple CLI progress bar without ANSI colors."""
    if not sys.stderr.isatty():
        return
    bar_width = 30
    filled = int(bar_width * percent / 100)
    bar = "#" * filled + "-" * (bar_width - filled)
    prefix = f"{label} - " if label else ""
    line = f"\r{prefix}[{bar}] {percent:5.1f}% | {time_str} | {speed_str}  "
    sys.stderr.write(line)
    sys.stderr.flush()


class DownloadCancelled(Exception):
    """Raised when we killed the download ourselves, not when it failed."""


def _download_queue_id():
    from ...playwright.captcha import _local

    return getattr(_local, "queue_id", None)


def _force_cancel_requested(queue_id=None):
    """Whether the web queue force-cancelled this download."""
    try:
        if queue_id is None:
            queue_id = _download_queue_id()
        if queue_id is None:
            return False

        from ...web.db import is_queue_force_cancelled

        return is_queue_force_cancelled(queue_id)
    except Exception:
        return False


def _run_ffmpeg_with_progress(node, overwrite_output=True, label=""):
    """Run an ffmpeg node and stream its progress output cleanly.

    Includes stall detection: if FFmpeg stops making progress (same frame/time
    values) for STALL_TIMEOUT seconds the process is killed so the caller's
    retry logic can kick in.
    """

    STALL_TIMEOUT = (
        60  # 60 seconds without progress → kill (must exceed reconnect_delay_max=30)
    )

    debug_mode = os.getenv("ANIWORLD_DEBUG_MODE", "0") == "1"
    is_tty = sys.stderr.isatty()

    # Regex to extract progress indicators from ffmpeg status lines
    _RE_FRAME = re.compile(r"frame=\s*(\d+)")
    _RE_TIME = re.compile(r"time=(\S+)")
    _RE_SPEED = re.compile(r"speed=\s*(\S+)")
    _RE_BITRATE = re.compile(r"bitrate=\s*(\S+)")
    _RE_SIZE = re.compile(r"size=\s*(\d+(?:\.\d+)?)\s*([kKmMgG])(?:i)?B", re.IGNORECASE)
    _RE_DURATION = re.compile(r"Duration:\s*(\d+:\d+:\d+\.\d+)")

    # Use shorter stats_period for smoother progress (1s in non-debug, 10s in debug)
    stats_period = "10" if debug_mode else "1"

    args = ffmpeg.compile(node, overwrite_output=overwrite_output)
    # A local remux (e.g. the "+faststart" pass) prints no progress lines for a
    # while; a growing output file is progress too.
    out_file = args[-2] if args and args[-1] == "-y" and len(args) > 1 else args[-1]
    out_size = [-1]

    def _output_grew():
        try:
            size = os.path.getsize(out_file)
        except (OSError, TypeError):
            return False
        grew = size > out_size[0]
        out_size[0] = size
        return grew

    if "-stats_period" not in args:
        args.insert(-1, "-stats_period")
        args.insert(-1, stats_period)

    process = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        universal_newlines=False,
    )

    # --- reader thread: reads stderr byte-by-byte and pushes complete lines ---
    line_queue = queue.Queue()

    def _reader():
        buf = bytearray()
        while True:
            char = process.stderr.read(1)
            if not char:
                # EOF – push whatever is left
                if buf:
                    line_queue.put(buf.decode("utf-8", errors="replace").strip())
                line_queue.put(None)  # sentinel
                return
            if char in (b"\r", b"\n"):
                if buf:
                    line_queue.put(buf.decode("utf-8", errors="replace").strip())
                    buf.clear()
            else:
                buf.extend(char)

    reader_thread = threading.Thread(target=_reader, daemon=True)
    reader_thread.start()

    # --- main loop: consume lines, log them, and watch for stalls ---
    stderr_lines = []  # collect non-progress stderr lines for error reporting
    last_frame = None
    last_time = None
    last_size_kb = None
    rate = RateMeter(start_bytes=0)
    last_change = last_look = time.monotonic()
    total_duration = 0.0
    cancelled = False

    _reset_ffmpeg_progress(active=True)

    try:
        while True:
            try:
                line_str = line_queue.get(timeout=1.0)
            except queue.Empty:
                # No new line within 1 s – check the stall timer and a cancel
                if _force_cancel_requested():
                    logger.info("[FFmpeg] Force cancel requested, stopping.")
                    cancelled = True
                    process.kill()
                    break
                if _output_grew():
                    last_change = time.monotonic()
                if time.monotonic() - last_change > STALL_TIMEOUT:
                    logger.warning(
                        "[FFmpeg] Stall detected – no progress for "
                        f"{STALL_TIMEOUT}s. Killing process."
                    )
                    process.kill()
                    break
                continue

            if line_str is None:
                # Reader thread finished (EOF)
                break

            # Log the line
            if line_str.startswith(("frame=", "size=")):
                # --- extract progress values ---
                cur_frame = None
                cur_time = None
                cur_time_str = ""
                cur_speed_str = ""
                cur_bitrate_str = ""
                cur_bw_str = ""
                m = _RE_FRAME.search(line_str)
                if m:
                    cur_frame = m.group(1)
                m = _RE_TIME.search(line_str)
                if m:
                    cur_time = m.group(1)
                    cur_time_str = m.group(1)
                m = _RE_SPEED.search(line_str)
                if m:
                    cur_speed_str = m.group(1)
                m = _RE_BITRATE.search(line_str)
                if m:
                    cur_bitrate_str = m.group(1)
                    if cur_bitrate_str.lower() == "n/a":
                        cur_bitrate_str = ""
                m = _RE_SIZE.search(line_str)
                if m:
                    size_val = float(m.group(1))
                    size_unit = m.group(2).lower()
                    size_kb = size_val * {"m": 1024, "g": 1024 * 1024}.get(size_unit, 1)
                    rate.add(size_kb * 1024)
                    cur_bw_str = rate.label()
                    last_size_kb = size_kb

                # Compute percentage
                percent = 0.0
                media_pos = None
                if cur_time_str:
                    media_pos = _parse_ffmpeg_time(cur_time_str)
                if total_duration > 0 and media_pos is not None:
                    percent = min((media_pos / total_duration) * 100, 100.0)

                # Update global progress for web UI
                with _ffmpeg_progress_lock:
                    prev_bw = _ffmpeg_progress.get("bandwidth", "")
                    _ffmpeg_progress.update(
                        percent=round(percent, 1),
                        time=cur_time_str,
                        speed=cur_speed_str,
                        bandwidth=cur_bw_str or prev_bw,
                        active=True,
                        media_pos=media_pos,
                        media_total=total_duration or None,
                        speed_x=_parse_speed_multiplier(cur_speed_str),
                    )
                    if last_size_kb is not None:
                        _ffmpeg_progress["bytes_done"] = int(last_size_kb * 1024)

                if debug_mode:
                    logger.info(f"[FFmpeg Progress] {line_str}")
                elif is_tty:
                    _print_cli_progress(percent, cur_time_str, cur_speed_str, label)

                # --- stall and force cancel detection ---
                if cur_frame != last_frame or cur_time != last_time or _output_grew():
                    last_frame = cur_frame
                    last_time = cur_time
                    last_change = time.monotonic()
                elif time.monotonic() - last_change > STALL_TIMEOUT:
                    logger.warning(
                        "[FFmpeg] Stall detected – no progress for "
                        f"{STALL_TIMEOUT}s. Killing process."
                    )
                    process.kill()
                    break

                if _force_cancel_requested():
                    logger.info("[FFmpeg] Force cancel requested, stopping.")
                    cancelled = True
                    process.kill()
                    break
            elif line_str:
                # Try to capture total duration from ffmpeg header
                if total_duration == 0.0:
                    dm = _RE_DURATION.search(line_str)
                    if dm:
                        total_duration = _parse_ffmpeg_time(dm.group(1))

                logger.debug(f"[FFmpeg] {line_str}")
                stderr_lines.append(line_str)
                del stderr_lines[:-2000]  # endless warnings must not fill the memory

                # Warnings alone are no progress, and a cancel counts here too
                if time.monotonic() - last_look >= 1:
                    last_look = time.monotonic()
                    if _force_cancel_requested():
                        logger.info("[FFmpeg] Force cancel requested, stopping.")
                        cancelled = True
                        process.kill()
                        break
                    if _output_grew():
                        last_change = last_look
                    elif last_look - last_change > STALL_TIMEOUT:
                        logger.warning(
                            "[FFmpeg] Stall detected – no progress for "
                            f"{STALL_TIMEOUT}s. Killing process."
                        )
                        process.kill()
                        break

        # Clear the progress line in CLI
        if not debug_mode and is_tty:
            sys.stderr.write("\r" + " " * 120 + "\r")
            sys.stderr.flush()

    except KeyboardInterrupt:
        try:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        except OSError:
            pass
        reader_thread.join(timeout=5)
        raise
    finally:
        _reset_ffmpeg_progress(active=False)

    reader_thread.join(timeout=5)
    process.wait()
    # We killed it on purpose, so the non-zero exit code and whatever ffmpeg
    # printed on its way out are not worth reporting.
    if cancelled:
        raise DownloadCancelled("Download cancelled")
    if process.returncode != 0:
        detail = (
            "\n".join(stderr_lines[-20:])
            if stderr_lines
            else f"exit code {process.returncode}"
        )
        logger.warning(f"[FFmpeg] Process failed (rc={process.returncode}):\n{detail}")
        raise RuntimeError(f"ffmpeg error (rc={process.returncode}): {detail}")


def movie_folder_enabled():
    """Whether movies get their own folder instead of landing in the root."""
    return os.getenv("ANIWORLD_MOVIE_FOLDER", "1") != "0"


def _finalize_episode(temp_path, episode_path, label="", owner=None):
    """Move `temp_path` onto `episode_path`, remuxing when containers differ.

    The muxer always writes Matroska, so a naming template ending in `.mp4`
    used to produce MKV data inside an `.mp4` file. Remuxing here keeps the
    file honest. Stream copy is tried first; only a codec the target container
    cannot hold forces a re-encode.
    """
    if owner is not None:
        for name in vars(owner):
            if name.endswith("__is_downloaded"):
                setattr(owner, name, None)
    source_ext = temp_path.suffix.lower().lstrip(".")
    target_ext = episode_path.suffix.lower().lstrip(".")

    if target_ext == source_ext or target_ext not in ("mkv", "mp4"):
        move_into_place(temp_path, episode_path)
        remove_staging_folder(episode_path)
        if owner is not None:
            _finalize_resolution_naming(owner)
        return

    converted = staging_path(episode_path, f".convert.{target_ext}")
    output_kwargs = {"c": "copy", "map": "0"}
    if target_ext == "mp4":
        output_kwargs["movflags"] = "+faststart"

    try:
        logger.debug(f"[REMUXING] {source_ext} -> {target_ext}")
        _run_ffmpeg_with_progress(
            ffmpeg.input(str(temp_path)).output(str(converted), **output_kwargs),
            label=label,
        )
    except RuntimeError:
        if target_ext != "mp4":
            raise
        logger.warning(
            "[REMUXING] stream copy into MP4 failed, re-encoding to H.264/AAC"
        )
        converted.unlink(missing_ok=True)
        _run_ffmpeg_with_progress(
            ffmpeg.input(str(temp_path)).output(
                str(converted),
                map="0",
                vcodec="libx264",
                preset="veryfast",
                crf=20,
                acodec="aac",
                audio_bitrate="192k",
                movflags="+faststart",
            ),
            label=label,
        )

    move_into_place(converted, episode_path)
    temp_path.unlink(missing_ok=True)
    remove_staging_folder(episode_path)
    if owner is not None:
        _finalize_resolution_naming(owner)


def _download_direct_http(episode_path, stream_url, file_name):
    """Download a video via direct HTTP (e.g. pixeldrain). Shared helper."""
    temp_file = staging_path(episode_path, ".temp_dl.mp4")
    ep_label = file_name or ""

    try:
        logger.debug(f"[DOWNLOADING] {ep_label} via direct download")
        from ...config import DEFAULT_USER_AGENT

        resp = niquests.get(
            stream_url,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            stream=True,
            timeout=30,
        )
        resp.raise_for_status()

        total = int(resp.headers.get("Content-Length", 0))
        downloaded = 0
        rate = RateMeter(start_bytes=0)
        next_look = 0.0

        _reset_ffmpeg_progress(active=True)

        with open(temp_file, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                f.write(chunk)
                downloaded += len(chunk)
                # Once a second is enough, every look opens the database
                if time.monotonic() >= next_look:
                    next_look = time.monotonic() + 1
                    if _force_cancel_requested():
                        raise DownloadCancelled("Download cancelled")

                rate.add(downloaded)
                bw_str = rate.label()

                # Without a Content-Length there is no percentage, but the
                # bytes written so far are still worth showing.
                if not total:
                    with _ffmpeg_progress_lock:
                        prev_bw = _ffmpeg_progress.get("bandwidth", "")
                        _ffmpeg_progress.update(
                            bandwidth=bw_str or prev_bw,
                            bytes_done=downloaded,
                            active=True,
                        )
                    continue

                pct = downloaded / total * 100
                mb = downloaded / 1024 / 1024
                total_mb = total / 1024 / 1024
                with _ffmpeg_progress_lock:
                    prev_bw = _ffmpeg_progress.get("bandwidth", "")
                    _ffmpeg_progress.update(
                        percent=round(pct, 1),
                        time=f"{mb:.1f}/{total_mb:.1f} MB",
                        speed="",
                        bandwidth=bw_str or prev_bw,
                        active=True,
                        bytes_done=downloaded,
                        bytes_total=total,
                    )

                if sys.stderr.isatty():
                    sys.stderr.write(
                        f"\r{ep_label} - [{int(pct):3d}%] {mb:.1f}/{total_mb:.1f} MB  "
                    )
                    sys.stderr.flush()

        if sys.stderr.isatty():
            sys.stderr.write("\r" + " " * 80 + "\r")
            sys.stderr.flush()

        # A server may close the connection early without an error. A packed
        # answer is unpacked on the way, its length says nothing here.
        if total and downloaded < total and not resp.headers.get("Content-Encoding"):
            raise ConnectionError(
                f"The connection ended early: {downloaded} of {total} bytes"
            )
        _finalize_episode(temp_file, episode_path, ep_label)
    except Exception:
        if temp_file.exists():
            temp_file.unlink()
        raise
    finally:
        _reset_ffmpeg_progress(active=False)


# Parts of one stream never start further apart than this. A larger difference
# means their clocks have nothing to do with each other.
MAX_START_OFFSET = 2.0

# Two versions of an episode whose lengths differ by more than this were cut
# differently, so the sound of one does not fit the picture of the other.
MAX_LENGTH_DIFFERENCE = 5.0


def _media_time(path, field):
    """`start_time` or `duration` of a local file in seconds, None if unknown."""
    try:
        return float(ffmpeg.probe(str(path))["format"][field])
    except (ffmpeg.Error, OSError, KeyError, TypeError, ValueError):
        return None


def _start_offset(video_path, audio_path):
    """Seconds the audio file starts after the video file.

    FFmpeg moves the start of every input to zero, so an offset between two
    files of the same stream is lost unless it is handed over.
    """
    video_start = _media_time(video_path, "start_time")
    audio_start = _media_time(audio_path, "start_time")
    if video_start is None or audio_start is None:
        return 0.0
    offset = audio_start - video_start
    return offset if abs(offset) <= MAX_START_OFFSET else 0.0


def _audio_input(path, offset):
    """Open an audio file, moved by `offset` seconds when that matters."""
    if abs(offset) < 0.001:
        return ffmpeg.input(str(path))
    return ffmpeg.input(str(path), itsoffset=round(offset, 3))


def _check_same_cut(episode_path, audio_path):
    """Refuse to add audio that belongs to a differently cut version."""
    have = _media_time(episode_path, "duration")
    new = _media_time(audio_path, "duration")
    if have is None or new is None or abs(have - new) <= MAX_LENGTH_DIFFERENCE:
        return
    raise ProviderUnavailable(
        f"audio does not fit the existing file: it is {abs(have - new):.0f}s "
        f"{'longer' if new > have else 'shorter'}"
    )


SAME_CUT_SHARE = 0.9  # sound shorter than this was not loaded completely


def _fitted_audio(episode_path, audio_path, offset):
    """Open downloaded audio so that it runs in time with the existing file.

    The sound itself decides. Only when it cannot be compared the lengths do,
    and the ``offset`` the stream came with is kept.
    """
    lengths = [_media_time(path, "duration") for path in (episode_path, audio_path)]
    fit = align.UNKNOWN
    if None not in lengths:
        fit = align.measure(episode_path, audio_path, min(lengths))
    if fit.same_cut is None:
        _check_same_cut(episode_path, audio_path)
        return _audio_input(audio_path, offset)
    if not fit.same_cut:
        raise ProviderUnavailable(
            "audio does not fit the existing file: it was cut differently"
        )
    if lengths[1] < lengths[0] * SAME_CUT_SHARE:
        raise ProviderUnavailable(
            f"the audio ends early: {lengths[1]:.0f} of {lengths[0]:.0f} seconds"
        )
    if fit.offset > 0:
        _drop_start(audio_path, fit.offset)
        return ffmpeg.input(str(audio_path))
    return _audio_input(audio_path, -fit.offset)


def _drop_start(path, seconds):
    """Cut off the first moments of an audio file.

    Seeking while muxing would keep them and start the picture later instead.
    """
    path = Path(path)
    shorter = path.with_name(f"{path.stem}.cut{path.suffix}")
    try:
        ffmpeg.input(str(path)).output(
            str(shorter), ss=round(seconds, 3), c="copy", map="0:a:0"
        ).run(overwrite_output=True, quiet=True)
        os.replace(shorter, path)
    finally:
        shorter.unlink(missing_ok=True)


def _local_hls_inputs(video_path, audio_path):
    video = ffmpeg.input(str(video_path))
    if audio_path is not None:
        offset = _start_offset(video_path, audio_path)
        return video.video, _audio_input(audio_path, offset).audio
    return (video,)


def _assemble_local_hls(
    video_path, audio_path, output_path, video_codec, stream_metadata, label
):
    """Write downloaded HLS media to one file, using separate audio when present."""
    _run_ffmpeg_with_progress(
        ffmpeg.output(
            *_local_hls_inputs(video_path, audio_path),
            str(output_path),
            vcodec=video_codec,
            acodec="copy",
            **stream_metadata,
        ),
        label=label,
    )


def _download_hls_stream(
    episode_path, stream_url, file_name, audio_lang="jpn", owner=None
):
    """Download a Hanime HLS stream with per-segment retries."""
    ep_label = file_name or ""
    temp_full = staging_path(episode_path, ".temp_full.mkv")
    temp_prefix = staging_path(episode_path, ".hanime_hls")
    stream_metadata = {"metadata:s:a:0": f"language={audio_lang}"}

    try:
        logger.debug(f"[DOWNLOADING] {ep_label} via HLS stream")
        video_codec = get_video_codec()
        from ...config import DEFAULT_USER_AGENT, GLOBAL_SESSION
        from .hls import HLSUnsupported, cleanup_temp_files, download_hls_parallel

        headers = {
            "User-Agent": GLOBAL_SESSION.headers.get("User-Agent", DEFAULT_USER_AGENT),
            "Referer": "https://hanime.tv/",
            "Origin": "https://hanime.tv",
        }
        try:
            written = download_hls_parallel(
                stream_url,
                temp_prefix,
                headers=headers,
                preferred_audio_lang=audio_lang,
                label=ep_label,
            )
        except HLSUnsupported as exc:
            logger.debug(
                f"[HLS] parallel Hanime download unsupported ({exc}); using FFmpeg"
            )
            written = []

        if written:
            _assemble_local_hls(
                written[0],
                written[1] if len(written) > 1 else None,
                temp_full,
                video_codec,
                stream_metadata,
                ep_label,
            )
        else:
            _download_full_stream(
                stream_url,
                temp_full,
                {
                    "reconnect": 1,
                    "reconnect_delay_max": 30,
                    "allowed_extensions": "ALL",
                    "headers": "".join(
                        f"{key}: {value}\r\n" for key, value in headers.items()
                    ),
                },
                headers,
                stream_metadata,
                video_codec,
                ep_label,
                audio_lang,
            )

        _finalize_episode(temp_full, episode_path, ep_label, owner=owner)
    except Exception:
        if temp_full.exists():
            temp_full.unlink()
        raise
    finally:
        try:
            cleanup_temp_files(temp_prefix)
        except (ImportError, NameError, UnboundLocalError):
            pass


def download_hanime(self):
    """Download through Hanime only, refreshing expired streams on failure."""
    if platform.system() == "Windows":
        manager = DependencyManager()
        manager.fetch_binary("ffmpeg")

    _prepare_resolution_naming(self)

    if self._episode_path.exists():
        logger.debug(f"[SKIPPED] {self._file_name} (already downloaded)")
        return

    os.makedirs(self._folder_path, exist_ok=True)
    try:
        stream_url = self.stream_url
    except Exception as exc:
        raise RuntimeError(f"Hanime download failed: {exc}") from exc

    last_error = None
    for attempt in range(1, 4):
        try:
            _download_hls_stream(
                self._episode_path,
                stream_url,
                _progress_file_name(self),
                owner=self,
            )
            return
        except DownloadCancelled:
            raise
        except Exception as exc:
            last_error = exc
            if attempt < 3:
                logger.warning(
                    f"Hanime download attempt {attempt}/3 failed: {exc}; retrying with a fresh stream"
                )
                time.sleep(attempt)
                try:
                    stream_url = self.refresh_stream_url()
                except Exception as refresh_exc:
                    raise RuntimeError(
                        f"Hanime download failed: {refresh_exc}"
                    ) from refresh_exc

    raise RuntimeError(
        f"Hanime download failed after 3 attempts: {last_error}"
    ) from last_error


class _HLSManualUnsupported(Exception):
    """Raised when the manual HLS segment fetcher can't handle a playlist."""


_HLS_MEDIA_EXTS = (".ts", ".m4s", ".mp4", ".m4a", ".m4v", ".aac", ".mp3", ".mov")


def _fetch_hls_byte_range(session, url, headers, timeout, byte_range):
    start, end = byte_range
    expected_size = end - start + 1
    headers = {**headers, "Range": f"bytes={start}-{end}"}
    error = f"Invalid HLS byte-range response for {start}-{end}"

    with session.get(url, headers=headers, timeout=timeout, stream=True) as resp:
        resp.raise_for_status()
        content_range = resp.headers.get("Content-Range", "").lower()
        if resp.status_code != 206 or not content_range.startswith(
            f"bytes {start}-{end}/"
        ):
            raise ValueError(error)

        data = bytearray()
        for chunk in resp.iter_content(chunk_size=min(64 * 1024, expected_size + 1)):
            if len(data) + len(chunk) > expected_size:
                raise ValueError(error)
            data.extend(chunk)
        if len(data) != expected_size:
            raise ValueError(error)
        return data


class _SegmentRefused(Exception):
    """A host asked for fewer requests instead of sending the segment."""


def _get_segment(session, url, headers, timeout, check_cancelled):
    """GET one segment, keeping to the pace its host allows."""
    from .hls import THROTTLE_CODES, _retry_after, _throttle_for, check_complete

    throttle = _throttle_for(url)
    throttle.acquire(check_cancelled)
    try:
        resp = session.get(url, headers=headers, timeout=timeout)
        if getattr(resp, "status_code", 200) in THROTTLE_CODES:
            throttle.refused(_retry_after(resp))
            raise _SegmentRefused(f"HTTP {resp.status_code}: the host refuses segments")
        resp.raise_for_status()
        content = resp.content
        check_complete(resp, content)
        throttle.answered()
        return content
    finally:
        throttle.release()


def _fetch_hls_segment(
    session,
    seg_url,
    headers,
    hosts,
    timeout=90,
    *,
    byte_range=None,
    check_cancelled=lambda: None,
):
    """Download one HLS segment, failing over across mirror hosts.

    Some hosters serve segments from a rotating pool of mirror hosts that all
    return byte-identical content, so a single host's transient failure (e.g. a
    Cloudflare 522 origin timeout) no longer has to abort the whole download — we
    retry the same path on the other mirrors (two passes, short backoff) before
    giving up. Segments on a single host still just retry that host.

    A host that asks for fewer requests is left alone while another one can
    answer. Only when all of them refuse does the segment wait, up to
    THROTTLE_PATIENCE.
    """
    from urllib.parse import urlparse, urlunparse

    from .hls import THROTTLE_PATIENCE, _throttle_for

    parsed = urlparse(seg_url)
    ordered = [parsed.netloc] + [h for h in hosts if h and h != parsed.netloc]
    urls = [urlunparse(parsed._replace(netloc=host)) for host in ordered]
    give_up = None
    failures = 0
    while True:
        refused = False
        last_exc = None
        for url in sorted(urls, key=lambda url: _throttle_for(url).wait_time()):
            try:
                if byte_range is not None:
                    return _fetch_hls_byte_range(
                        session, url, headers, timeout, byte_range
                    )
                return _get_segment(session, url, headers, timeout, check_cancelled)
            except DownloadCancelled:
                raise
            except _SegmentRefused as exc:
                refused = True
                last_exc = exc
            except Exception as exc:
                last_exc = exc
        if refused:
            now = time.monotonic()
            give_up = give_up or now + THROTTLE_PATIENCE
            if now >= give_up:
                raise last_exc
            continue
        failures += 1
        if failures == 2:
            raise last_exc
        time.sleep(1.0)


def _manual_segment_data(session, segments, headers, hosts):
    """Yield the bytes of every segment in order, several fetched at once.

    Pieces cut out of one file by byte range stay sequential. A host that asks
    for fewer requests (429, 503) slows every worker down, as in hls.py.
    """
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor, wait
    from itertools import islice

    from .hls import get_concurrency

    def stop_if_forced():
        if _force_cancel_requested():
            raise DownloadCancelled("Download cancelled")

    workers = min(get_concurrency(), len(segments))
    if workers == 1 or any(byte_range for _, byte_range in segments):
        for url, byte_range in segments:
            yield _fetch_hls_segment(
                session,
                url,
                headers,
                hosts,
                byte_range=byte_range,
                check_cancelled=stop_if_forced,
            )
        return

    stop = threading.Event()
    local = threading.local()

    def check_cancelled():
        if stop.is_set():
            raise DownloadCancelled("Download cancelled")

    def fetch(url):
        check_cancelled()
        if getattr(local, "session", None) is None:
            local.session = niquests.Session()
        return _fetch_hls_segment(
            local.session, url, headers, hosts, check_cancelled=check_cancelled
        )

    upcoming = iter(segments)
    pending = deque()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        try:
            # A bounded window keeps memory flat however long the film is
            for url, _ in islice(upcoming, workers * 2):
                pending.append(pool.submit(fetch, url))
            while pending:
                while not wait([pending[0]], timeout=1).done:
                    if _force_cancel_requested():
                        raise DownloadCancelled("Download cancelled")
                data = pending[0].result()
                pending.popleft()
                yield data
                for url, _ in islice(upcoming, 1):
                    pending.append(pool.submit(fetch, url))
        finally:
            stop.set()
            for future in pending:
                future.cancel()


def _manual_hls_segments(playlist, base_url):
    from urllib.parse import urljoin

    from .hls import BYTE_RANGE_TAG

    segments = []
    pending = None
    for line in playlist.splitlines():
        line = line.strip()
        if line.startswith(f"{BYTE_RANGE_TAG}:"):
            match = re.fullmatch(r"([0-9]+)(?:@([0-9]+))?", line.split(":", 1)[1])
            if pending is not None or not match or int(match[1]) == 0:
                raise _HLSManualUnsupported("invalid byte range")
            pending = match
        elif line and not line.startswith("#"):
            url = urljoin(base_url, line)
            byte_range = None
            if pending is not None:
                if pending[2] is not None:
                    start = int(pending[2])
                else:
                    previous_url, previous_range = (
                        segments[-1] if segments else (None, None)
                    )
                    if previous_url != url or previous_range is None:
                        raise _HLSManualUnsupported("byte range has no previous offset")
                    start = previous_range[1] + 1
                byte_range = (start, start + int(pending[1]) - 1)
                pending = None
            segments.append((url, byte_range))
    if pending is not None:
        raise _HLSManualUnsupported("byte range has no segment")
    return segments


def _download_hls_manual(
    m3u8_url, headers, temp_ts, label="", preferred_audio_lang=None
):
    """Fetch HLS segments over HTTP and return the video and optional audio paths.

    Some hosters disguise their segments with non-media extensions
    (`.jpg`, `.css`, `.txt`) served from rotating hosts. Strict FFmpeg builds
    refuse those through the HLS demuxer even with `-allowed_extensions ALL`, so
    we bypass the demuxer entirely: download each segment ourselves (they are
    plain MPEG-TS) and concatenate them, then let FFmpeg remux the local file.

    Raises `_HLSManualUnsupported` for playlists this simple path shouldn't take
    over, such as encrypted or ordinary media segments.
    """
    session = niquests.Session()
    req_headers = {"Accept-Encoding": "identity"}
    req_headers.update(headers or {})

    resp = session.get(m3u8_url, headers=req_headers, timeout=30)
    resp.raise_for_status()
    playlist = resp.text
    if "#EXTM3U" not in playlist:
        raise _HLSManualUnsupported("not an m3u8 playlist")

    # Master playlist → follow the highest-bandwidth variant, as hls.py does.
    if "#EXT-X-STREAM-INF" in playlist:
        from .hls import (
            HLSUnsupported,
            _best_variant,
            _default_headers,
            _download_hls_playlists,
            _parse_master_playlist,
            _select_audio_rendition,
        )

        variants, renditions = _parse_master_playlist(playlist, m3u8_url)
        if not variants:
            raise _HLSManualUnsupported("master playlist with no variants")
        variant = _best_variant(variants)
        audio = _select_audio_rendition(
            renditions, variant.audio_group, preferred_audio_lang
        )
        if audio is not None:
            try:
                video_path, audio_path = _download_hls_playlists(
                    variant.uri,
                    audio.uri,
                    temp_ts,
                    _default_headers(req_headers),
                    label,
                )
            except HLSUnsupported as exc:
                raise _HLSManualUnsupported(str(exc)) from exc
            return video_path, audio_path

        m3u8_url = variant.uri
        resp = session.get(m3u8_url, headers=req_headers, timeout=30)
        resp.raise_for_status()
        playlist = resp.text

    if "#EXT-X-KEY" in playlist:
        raise _HLSManualUnsupported("encrypted playlist")
    # fMP4 segments are unreadable without their init segment, which plain
    # concatenation would leave out
    if "#EXT-X-MAP" in playlist:
        raise _HLSManualUnsupported("fMP4 playlist with an init segment")

    segments = _manual_hls_segments(playlist, m3u8_url)
    if not segments:
        raise _HLSManualUnsupported("no segments")

    def _is_standard(url):
        path = url.split("?", 1)[0].lower()
        return path.endswith(_HLS_MEDIA_EXTS)

    if all(_is_standard(url) for url, _ in segments):
        raise _HLSManualUnsupported("standard segments (leave to ffmpeg)")

    # Pool of interchangeable mirror hosts to fail a segment over to (see
    # _fetch_hls_segment): every host the playlist uses, plus the playlist's own.
    from urllib.parse import urlparse

    seg_hosts = list(
        dict.fromkeys(
            [urlparse(url).netloc for url, _ in segments] + [urlparse(m3u8_url).netloc]
        )
    )

    from .hls import _ProgressTracker

    total = len(segments)
    tracker = _ProgressTracker(total, label)
    ep = os.path.splitext(label)[0] if label else ""
    logger.debug(f"[DOWNLOADING] {ep} via manual HLS ({total} segments)")
    try:
        with open(temp_ts, "wb") as out:
            for data in _manual_segment_data(session, segments, req_headers, seg_hosts):
                written = out.write(data)
                if _force_cancel_requested():
                    raise DownloadCancelled("Download cancelled")
                tracker.advance(written)
    except Exception:
        try:
            temp_ts.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    finally:
        _reset_ffmpeg_progress(active=False)
    return temp_ts, None


def download_provider_hls(stream_url, headers, output_path):
    """Handle --provider-url playlists with disguised segments such as Vidara's .js."""
    with TemporaryDirectory(dir=output_path.parent) as workdir:
        try:
            video, audio = _download_hls_manual(
                stream_url, headers, Path(workdir) / "video.ts", output_path.name
            )
        except _HLSManualUnsupported:
            return False
        ffmpeg.output(
            *_local_hls_inputs(video, audio), str(output_path), c="copy"
        ).run()
        return True


def _hls_rendition_download(stream_url, temp_prefix, headers, audio_code, ep_label):
    """Fetch an HLS stream, selecting the ``audio_code`` audio rendition.

    Used when the wanted audio is a *separate*
    ``#EXT-X-MEDIA:TYPE=AUDIO`` rendition inside a multi-audio master rather than
    the muxed default — the plain FFmpeg/manual paths would grab the default
    track instead. Returns ``(video_path, audio_path)`` (``audio_path`` is None
    when the stream turned out to be muxed after all), or None when the parallel
    downloader can't handle the playlist and the caller should fall back.
    """
    from .hls import HLSUnsupported, download_hls_parallel

    try:
        written = download_hls_parallel(
            stream_url,
            temp_prefix,
            headers=headers,
            preferred_audio_lang=audio_code,
            label=ep_label,
        )
    except HLSUnsupported as exc:
        logger.debug(f"[HLS] rendition download unsupported ({exc}); falling back")
        return None
    if not written:
        return None
    video = written[0]
    audio = written[1] if len(written) >= 2 else None
    return video, audio


def _download_full_stream_parallel(
    stream_url, temp_full, headers, stream_metadata, video_codec, ep_label, audio_code
):
    """Fetch a plain HLS stream with several segment downloads at once.

    FFmpeg reads an HLS playlist one segment after the other over a single
    connection, which leaves most of the line idle on hosters that cap the
    speed per connection (VOE: ~35 Mbit/s with one, ~110 with 16). True when
    ``temp_full`` was written, False to let FFmpeg take over: for playlists the
    parallel fetcher does not support and after any failure of its own, so a
    hiccup here never costs the download.
    """
    from .hls import (
        HLSUnsupported,
        SegmentMissing,
        cleanup_temp_files,
        download_hls_parallel,
    )

    temp_prefix = temp_full.with_suffix(".hlspar")
    try:
        written = download_hls_parallel(
            stream_url,
            temp_prefix,
            headers=headers,
            preferred_audio_lang=audio_code,
            label=ep_label,
        )
        _assemble_local_hls(
            written[0],
            written[1] if len(written) > 1 else None,
            temp_full,
            video_codec,
            stream_metadata,
            ep_label,
        )
        return True
    except DownloadCancelled:
        raise
    except HLSUnsupported as exc:
        logger.debug(f"[HLS] parallel fetch not used ({exc}); using FFmpeg")
    except SegmentMissing as exc:
        raise ProviderUnavailable(f"part of the video is missing: {exc}") from exc
    except Exception as exc:
        logger.warning(f"[HLS] parallel fetch failed ({exc}); using FFmpeg")
        temp_full.unlink(missing_ok=True)
    finally:
        cleanup_temp_files(temp_prefix)
    return False


def _download_full_stream(
    stream_url,
    temp_full,
    input_kwargs,
    headers,
    stream_metadata,
    video_codec,
    ep_label,
    audio_code,
):
    """Fetch audio+video into `temp_full`.

    For an HLS playlist we first try the manual segment fetcher (needed for
    hosters that disguise segments with non-media extensions); it opts out for
    normal/encrypted playlists, which then take the FFmpeg path.
    """
    if ".m3u8" in stream_url.split("?", 1)[0].lower():
        from .hls import cleanup_temp_files

        temp_ts = temp_full.with_suffix(".seg.ts")
        try:
            video_path, audio_path = _download_hls_manual(
                stream_url, headers, temp_ts, ep_label, preferred_audio_lang=audio_code
            )
        except _HLSManualUnsupported as exc:
            logger.debug(f"[HLS] manual fetch not used ({exc}); trying parallel")
            if _download_full_stream_parallel(
                stream_url,
                temp_full,
                headers,
                stream_metadata,
                video_codec,
                ep_label,
                audio_code,
            ):
                return
        else:
            try:
                _assemble_local_hls(
                    video_path,
                    audio_path,
                    temp_full,
                    video_codec,
                    stream_metadata,
                    ep_label,
                )
                return
            finally:
                temp_ts.unlink(missing_ok=True)
                if audio_path is not None:
                    cleanup_temp_files(temp_ts)

    _run_ffmpeg_with_progress(
        ffmpeg.input(stream_url, **input_kwargs).output(
            str(temp_full),
            vcodec=video_codec,
            acodec="copy",
            **stream_metadata,
        ),
        label=ep_label,
    )
    _refuse_holes(stream_url, headers, temp_full)


# Seconds without a picture that no video has by itself
LONGEST_STILL = 3
# A file may be this much shorter than its playlist says
WHOLE_SHARE = 0.95


def _refuse_short(stream_url, headers, path):
    """Raise when a file is clearly shorter than its HLS playlist says."""
    if ".m3u8" not in stream_url.split("?", 1)[0].lower():
        return
    from .hls import playlist_seconds

    wanted, length = (
        playlist_seconds(stream_url, headers),
        _media_time(path, "duration"),
    )
    if wanted and length and length < wanted * WHOLE_SHARE:
        raise ProviderUnavailable(
            f"part of the video is missing: {length:.0f} of {wanted:.0f} seconds"
        )


def _refuse_holes(stream_url, headers, path):
    """Raise when FFmpeg skipped parts of an HLS stream it could not load.

    It only mentions them in its log and reports success, and the file would
    count as a complete episode, or even replace a good one.
    """
    if ".m3u8" not in stream_url.split("?", 1)[0].lower():
        return
    _refuse_short(stream_url, headers, path)
    for stream, what in (("v:0", "picture"), ("a:0", "sound")):
        still = _longest_still(path, stream)
        if still > LONGEST_STILL:
            raise ProviderUnavailable(
                f"part of the video is missing: no {what} for {still:.0f} seconds"
            )


def _longest_still(path, stream="v:0"):
    """The longest time between two packets of a stream, 0 when unknown."""
    try:
        done = subprocess.run(
            [
                *("ffprobe", "-v", "error", "-select_streams", stream),
                *("-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)),
            ],
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 0
    times = []
    for line in done.stdout.splitlines():
        try:
            times.append(float(line.strip().strip(",")))
        except ValueError:  # "N/A"
            continue
    times.sort()
    return max((b - a for a, b in pairwise(times)), default=0)


def download(self):
    """Download required audio/video streams for an episode (AniWorld + serienstream.to) with retry logic."""
    if platform.system() == "Windows":
        manager = DependencyManager()
        manager.fetch_binary("ffmpeg")

    max_retries = 3
    provider_order = _get_provider_attempt_order(self)
    provider_errors = {}
    _prepare_resolution_naming(self)
    episode_metadata = {}
    if hasattr(self, "season_episode_number"):
        # A sister-site download is tagged with the episode it stands in for,
        # so the library still sees it as that episode
        source = getattr(self, "_mirror_source_url", None) or self.url
        episode_metadata["metadata"] = f"comment={EPISODE_URL_PREFIX}{source}"

    for provider_index, provider_name in enumerate(provider_order):
        _set_selected_provider(self, provider_name)

        # MoflixClick's extractor already checks each advertised HLS mirror.
        # Repeating a failed full download three times can leave its queue item
        # at 0% for minutes before trying another provider or reporting failure.
        provider_retries = (
            1 if provider_name in SINGLE_ATTEMPT_PROVIDERS else max_retries
        )
        for attempt in range(1, provider_retries + 1):
            try:
                _reset_provider_resolution_cache(self)
                headers = PROVIDER_HEADERS_D.get(provider_name, {})
                check = check_downloaded(self._episode_path)
                input_kwargs = {
                    "reconnect": 1,
                    "reconnect_streamed": 1,
                    "reconnect_delay_max": 30,  # wait up to 30s for connection recovery
                }
                if headers:
                    header_list = [f"{k}: {v}" for k, v in headers.items()]
                    input_kwargs["headers"] = "\r\n".join(header_list) + "\r\n"

                # Covers every host in config.STO_DOMAINS/STO_IP
                is_serienstream = is_sto_host(getattr(self, "url", "") or "")

                if is_serienstream and hasattr(self, "_normalize_language"):
                    audio_enum, sub_enum = self._normalize_language(
                        self.selected_language
                    )
                    audio_code = {
                        "German": "deu",
                        "English": "eng",
                        "Japanese": "jpn",
                    }.get(getattr(audio_enum, "value", None))
                    if not audio_code:
                        raise ValueError(
                            f"Unsupported audio language for serienstream.to: {audio_enum}"
                        )
                    # German Sub burns German subtitles into the video track
                    sub_video_code = {"German": "deu"}.get(
                        getattr(sub_enum, "value", None)
                    )
                    wants_clean_video = sub_video_code is None
                else:
                    selected_key = INVERSE_LANG_LABELS[self.selected_language]
                    audio_enum, sub_enum = LANG_KEY_MAP[selected_key]

                    audio_code = LANG_CODE_MAP[audio_enum]
                    wants_clean_video = sub_enum == Subtitles.NONE
                    sub_video_code = (
                        None if wants_clean_video else LANG_CODE_MAP[sub_enum]
                    )

                has_video = bool(check["video_langs"])
                has_audio = audio_code in check["audio_langs"]

                need_audio = not has_audio
                if not has_video:
                    need_video = True
                elif not wants_clean_video:
                    need_video = sub_video_code not in check["video_langs"]
                else:
                    need_video = False

                if not need_audio and not need_video:
                    logger.debug(f"[SKIPPED] {self._file_name}")
                    return

                stream_url = self.stream_url
                # Some hosters disguise HLS segments as images. FFmpeg needs
                # these extensions allowed when fetching an m3u8 source.
                if ".m3u8" in (stream_url or "").split("?", 1)[0].lower():
                    input_kwargs["allowed_extensions"] = "ALL"
                    # With a chunked playlist response this makes FFmpeg
                    # reload the playlist endlessly instead of reading segments.
                    del input_kwargs["reconnect_streamed"]

                os.makedirs(self._folder_path, exist_ok=True)

                ep_label = _progress_file_name(self)

                full_stream_needed = need_audio and need_video

                # Some providers serve the wanted audio as
                # a separate HLS rendition rather than the muxed default; the
                # episode opts into rendition-aware fetching so we pick the right
                # track instead of the default one.
                select_rendition = getattr(self, "_separate_audio_rendition", False)

                temp_audio = staging_path(self._episode_path, ".temp_audio.mkv")
                temp_video = staging_path(self._episode_path, ".temp_video.mkv")
                temp_full = staging_path(self._episode_path, ".temp_full.mkv")

                if full_stream_needed:
                    logger.debug(
                        f"[DOWNLOADING] full preset (audio + video together) via {provider_name}"
                    )

                    stream_metadata = {
                        **episode_metadata,
                        "metadata:s:a:0": f"language={audio_code}",
                    }
                    if (not wants_clean_video) and sub_video_code:
                        stream_metadata["metadata:s:v:0"] = f"language={sub_video_code}"

                    video_codec = get_video_codec()
                    rendition_done = False
                    if select_rendition:
                        from .hls import cleanup_temp_files

                        temp_prefix = temp_full.with_suffix(".hlswork")
                        result = _hls_rendition_download(
                            stream_url, temp_prefix, headers, audio_code, ep_label
                        )
                        if result is not None:
                            video_path, audio_path = result
                            try:
                                _assemble_local_hls(
                                    video_path,
                                    audio_path,
                                    temp_full,
                                    video_codec,
                                    stream_metadata,
                                    ep_label,
                                )
                                rendition_done = True
                            finally:
                                cleanup_temp_files(temp_prefix)

                    if not rendition_done:
                        _download_full_stream(
                            stream_url,
                            temp_full,
                            input_kwargs,
                            headers,
                            stream_metadata,
                            video_codec,
                            ep_label,
                            audio_code,
                        )

                    if self._episode_path.exists() and check.get("unreadable"):
                        # Muxing into a file ffmpeg cannot read fails every
                        # time; keep it aside instead of deleting it.
                        aside = self._episode_path.with_name(
                            self._episode_path.name + ".unreadable"
                        )
                        if self._episode_path.stat().st_size == 0:
                            self._episode_path.unlink()
                        else:
                            os.replace(self._episode_path, aside)
                            logger.warning(
                                f"Unreadable file kept as {aside.name}: {ep_label}"
                            )
                    if self._episode_path.exists():
                        inputs = [
                            ffmpeg.input(str(self._episode_path)),
                            ffmpeg.input(str(temp_full)),
                        ]
                        output_path = staging_path(self._episode_path, ".new.mkv")
                        _run_ffmpeg_with_progress(
                            ffmpeg.output(
                                *inputs, str(output_path), c="copy", **episode_metadata
                            )
                        )
                        _finalize_episode(
                            output_path, self._episode_path, ep_label, owner=self
                        )
                    else:
                        _finalize_episode(
                            temp_full, self._episode_path, ep_label, owner=self
                        )

                    if temp_full.exists():
                        temp_full.unlink()
                    return

                if need_audio:
                    logger.debug(f"[DOWNLOADING] audio stream via {provider_name}")
                    audio_done = False
                    audio_offset = 0.0
                    if select_rendition:
                        # Pull just the wanted audio rendition (e.g. the German
                        # dub) rather than the master's default track.
                        from .hls import cleanup_temp_files

                        temp_prefix = temp_audio.with_suffix(".hlswork")
                        result = _hls_rendition_download(
                            stream_url, temp_prefix, headers, audio_code, ep_label
                        )
                        if result is not None:
                            video_path, audio_path = result
                            audio_src = audio_path or video_path
                            if audio_path is not None:
                                audio_offset = _start_offset(video_path, audio_path)
                            try:
                                _run_ffmpeg_with_progress(
                                    ffmpeg.input(str(audio_src)).output(
                                        str(temp_audio),
                                        acodec="copy",
                                        map="0:a:0?",
                                        **{"metadata:s:a:0": f"language={audio_code}"},
                                    ),
                                    label=ep_label,
                                )
                                audio_done = True
                            finally:
                                cleanup_temp_files(temp_prefix)
                    if not audio_done:
                        _run_ffmpeg_with_progress(
                            ffmpeg.input(stream_url, **input_kwargs).output(
                                str(temp_audio),
                                acodec="copy",
                                map="0:a:0?",
                                **{"metadata:s:a:0": f"language={audio_code}"},
                            ),
                            label=ep_label,
                        )
                        _refuse_holes(stream_url, headers, temp_audio)
                        # The sound may start a little after the picture
                        start = _media_time(temp_audio, "start_time") or 0.0
                        if 0 < start <= MAX_START_OFFSET:
                            audio_offset = start

                if need_video:
                    logger.debug(f"[DOWNLOADING] video stream via {provider_name}")
                    video_codec = get_video_codec()
                    _run_ffmpeg_with_progress(
                        ffmpeg.input(stream_url, **input_kwargs).output(
                            str(temp_video),
                            vcodec=video_codec,
                            map="0:v:0?",
                            **(
                                {}
                                if wants_clean_video
                                else {"metadata:s:v:0": f"language={sub_video_code}"}
                            ),
                        ),
                        label=ep_label,
                    )
                    _refuse_holes(stream_url, headers, temp_video)

                logger.debug("[MUXING] combining streams")
                inputs = (
                    [ffmpeg.input(str(self._episode_path))]
                    if self._episode_path.exists()
                    else []
                )

                if need_audio:
                    if self._episode_path.exists() and not need_video:
                        inputs.append(
                            _fitted_audio(self._episode_path, temp_audio, audio_offset)
                        )
                    else:
                        inputs.append(_audio_input(temp_audio, audio_offset))
                if need_video:
                    inputs.append(ffmpeg.input(str(temp_video)))

                output_path = staging_path(self._episode_path, ".new.mkv")
                _run_ffmpeg_with_progress(
                    ffmpeg.output(
                        *inputs, str(output_path), c="copy", **episode_metadata
                    )
                )
                _finalize_episode(output_path, self._episode_path, ep_label, owner=self)

                for f in (temp_audio, temp_video):
                    if f.exists():
                        f.unlink()

                return

            except (
                KeyboardInterrupt,
                DownloadCancelled,
                PlayerVerificationTimeout,
            ) as e:
                # Clean up without opening another browser or trying another provider.
                _cleanup_episode_download(self)
                # A captcha of the hoster itself says nothing about the others
                if (
                    getattr(e, "hoster_only", False)
                    and provider_index + 1 < len(provider_order)
                    and not _force_cancel_requested()
                ):
                    provider_errors[provider_name] = e
                    logger.warning("%s asks for a captcha, trying on", provider_name)
                    break
                _remove_episode_dirs(self)
                raise

            except Exception as e:
                _cleanup_episode_download(self)

                if _force_cancel_requested():
                    _remove_episode_dirs(self)
                    raise

                # The same broken data twice: a third full download ends there too
                corrupt = "Invalid data found when processing input"
                broken_file = corrupt in str(e) and corrupt in str(
                    provider_errors.get(provider_name, "")
                )
                provider_errors[provider_name] = e
                logger.warning(
                    f"Download attempt {attempt}/{provider_retries} failed for provider "
                    f"{provider_name}: {e}"
                )
                if (
                    attempt < provider_retries
                    and not broken_file
                    and not isinstance(e, (PlayerLinkGone, ProviderUnavailable))
                ):
                    logger.debug(f"Retrying download with provider {provider_name}...")
                    continue

                next_provider = None
                if provider_index + 1 < len(provider_order):
                    next_provider = provider_order[provider_index + 1]
                if next_provider:
                    logger.warning(
                        f"Falling back from provider {provider_name} to "
                        f"{next_provider} for {getattr(self, 'url', 'episode')}"
                    )
                break

    _remove_episode_dirs(self)
    for error in provider_errors.values():
        if isinstance(error, PlayerVerificationTimeout):
            raise error  # solving it is what would help
    if provider_errors:
        raise RuntimeError(
            _build_provider_failure_message("Download", provider_errors)
        ) from list(provider_errors.values())[-1]
    raise RuntimeError("Download failed: no providers available")


def _mpv_args(self, title):
    """AniSkip flags (when enabled) followed by the base mpv options."""
    # AniSkip: AniWorld only; ignore for serienstream.to
    aniskip_enabled = os.getenv("ANIWORLD_ANISKIP", "0") == "1"
    skip_times = getattr(self, "skip_times", None) if aniskip_enabled else None

    if skip_times:
        from ...aniskip import build_mpv_flags, setup_aniskip

        setup_aniskip()
        skip_flags = build_mpv_flags(skip_times)
        logger.debug(f"[SKIP TIMES FOUND]: {skip_flags}")
    else:
        skip_flags = []

    return [
        *skip_flags,
        "--no-ytdl",
        "--fs",
        "--quiet",
        f"--force-media-title={title}",
    ]


def watch(self):
    """Watch the current episode with provider headers."""

    title = _media_title(self)
    print(f"[WATCHING] {title}")

    player_path = str(get_player_path())
    provider_order = _get_provider_attempt_order(self)
    provider_errors = {}

    mpv_args = _mpv_args(self, title)

    for provider_index, provider_name in enumerate(provider_order):
        _set_selected_provider(self, provider_name)
        max_retries = 3

        for attempt in range(1, max_retries + 1):
            try:
                _reset_provider_resolution_cache(self)
                stream_url = self.stream_url
                headers = PROVIDER_HEADERS_W.get(provider_name, {})
                cmd = _build_blocking_player_command(player_path, stream_url)

                cmd.extend(mpv_args)

                if headers:
                    cmd.extend(_build_player_header_args(headers))

                print(format_command_for_shell(cmd))
                process = subprocess.run(cmd, check=False)
                if process.returncode != 0:
                    raise RuntimeError(f"player exited with code {process.returncode}")
                return
            except PlayerVerificationTimeout:
                raise
            except Exception as e:
                provider_errors[provider_name] = e
                logger.warning(
                    f"Watch attempt {attempt}/{max_retries} failed for provider "
                    f"{provider_name}: {e}"
                )
                if attempt < max_retries and not isinstance(
                    e, (PlayerLinkGone, ProviderUnavailable)
                ):
                    logger.debug(f"Retrying watch with provider {provider_name}...")
                    continue

                next_provider = None
                if provider_index + 1 < len(provider_order):
                    next_provider = provider_order[provider_index + 1]
                if next_provider:
                    logger.warning(
                        f"Falling back from provider {provider_name} to "
                        f"{next_provider} for {getattr(self, 'url', 'episode')}"
                    )
                break

    if provider_errors:
        raise RuntimeError(
            _build_provider_failure_message("Watch", provider_errors)
        ) from list(provider_errors.values())[-1]
    raise RuntimeError("Watch failed: no providers available")


def syncplay(self):
    """Syncplay an episode (AniWorld + serienstream.to)."""

    title = _media_title(self)
    print(f"[Syncplaying] {title}")

    stream_url, provider_name = _resolve_stream_url_with_fallback(self, "Syncplay")

    syncplay_host = os.getenv("ANIWORLD_SYNCPLAY_HOST") or "syncplay.pl:8998"
    syncplay_password = os.getenv("ANIWORLD_SYNCPLAY_PASSWORD")

    # getpass.getuser() is usually fine, but can fail in some environments
    syncplay_username = os.getenv("ANIWORLD_SYNCPLAY_USERNAME")

    if not syncplay_username:
        try:
            syncplay_username = getpass.getuser()
        except Exception:
            syncplay_username = "AniWorld-Downloader"

    room = "AniWorld"
    file_name = title.replace(" ", "_")
    if hasattr(self, "season_episode_number"):
        from .naming import numbered_episode_path

        # Keep room IDs stable across title numbering and existing file names.
        file_name = numbered_episode_path(self, self.season_episode_number)[
            1
        ].stem.replace(" ", "_")

    if syncplay_password:
        room += (
            "-"
            + hashlib.sha256(f"-{file_name}-{syncplay_password}".encode()).hexdigest()
        )
    else:
        logger.debug(f"{room}-{file_name}")
        room += f"-{file_name}"

    syncplay_room = os.getenv("ANIWORLD_SYNCPLAY_ROOM") or room

    logger.debug(room)

    cmd = [
        str(get_syncplay_path()),
        "--no-gui",
        "--no-store",
        "--host",
        syncplay_host,
        "--room",
        syncplay_room,
        "--name",
        syncplay_username,
        "--player-path",
        str(get_player_path(use_iina=False)),
        stream_url,
        # "/home/user/Downloads/Caramelldansen.webm",
    ]

    # MPV flags come after this
    cmd.append("--")

    cmd.extend(_mpv_args(self, title))

    headers = PROVIDER_HEADERS_W.get(provider_name, {})

    if headers:
        cmd.extend(_build_player_header_args(headers))

    print(format_command_for_shell(cmd))
    logger.debug("\n" + format_command_for_shell(cmd))
    subprocess.run(cmd, check=False)


if __name__ == "__main__":
    from aniworld_plus.models import AniworldEpisode

    ep = AniworldEpisode(
        "https://aniworld.to/anime/stream/highschool-dxd/staffel-1/episode-1"
    )

    ep.syncplay()
