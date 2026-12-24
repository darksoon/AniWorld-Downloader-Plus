"""Parallel HLS segment downloader.

FFmpeg pulls HLS segments one at a time over a single connection, which makes
hosters that serve `master.m3u8` (VOE above all) far slower than the available
bandwidth allows. This module fetches the segments concurrently and writes them
back in playlist order, producing a file FFmpeg can then remux without any
network access.

Anything the parser does not fully understand raises `HLSUnsupported` so the
caller can fall back to letting FFmpeg handle the stream directly.
"""

import os
import re
import struct
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import niquests

try:
    from ...config import DEFAULT_USER_AGENT, logger
except ImportError:
    from aniworld_plus.config import DEFAULT_USER_AGENT, logger


class HLSUnsupported(Exception):
    """The playlist uses a feature this downloader cannot handle."""


DEFAULT_CONCURRENCY = 8
MAX_CONCURRENCY = 32
SEGMENT_RETRIES = 3
SEGMENT_TIMEOUT = 30
# "Too many requests" is no fault of the segment: slow down and wait, for at
# most this long per segment.
THROTTLE_PATIENCE = 300
THROTTLE_MAX_DELAY = 60
THROTTLE_CODES = (429, 503)
BYTE_RANGE_TAG = "#EXT-X-BYTERANGE"

# Audio rendition LANGUAGE values seen in the wild, keyed by ffmpeg lang code
_LANG_PREFIXES = {
    "deu": ("de", "ger", "deu"),
    "eng": ("en", "eng"),
    "jpn": ("ja", "jp", "jpn"),
}

_LANG_NAME_HINTS = {
    "deu": ("german", "deutsch"),
    "eng": ("english",),
    "jpn": ("japanese", "japanisch"),
}

# Names that say nothing about the language. VOE calls its only track "default".
_NEUTRAL_NAME = re.compile(
    r"(?:default|audio|sound|track|main|stereo|surround|aac|e?ac-?3|mp4a|und"
    r"|undefined|undetermined|unknown|[\W\d_])*",
    re.IGNORECASE,
)
_NEUTRAL_LANGUAGES = {"", "und", "mis", "mul", "zxx", "unk", "default"}

_ATTR_RE = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')


GONE_CODES = (404, 410)


class SegmentMissing(RuntimeError):
    """The hoster lost a part of the video. FFmpeg would just leave a hole."""


def get_concurrency():
    """Read the configured segment concurrency, clamped to a sane range."""
    raw = os.getenv("ANIWORLD_HLS_CONCURRENCY", str(DEFAULT_CONCURRENCY))
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_CONCURRENCY
    return max(1, min(value, MAX_CONCURRENCY))


def _parse_attributes(line):
    """Parse the `KEY=VALUE,KEY="VALUE"` tail of an EXT-X tag."""
    attrs = {}
    for key, value in _ATTR_RE.findall(line):
        attrs[key] = value.strip('"')
    return attrs


class _Variant:
    __slots__ = ("audio_group", "bandwidth", "uri")

    def __init__(self, uri, bandwidth, audio_group):
        self.uri = uri
        self.bandwidth = bandwidth
        self.audio_group = audio_group


class _Rendition:
    __slots__ = ("group_id", "is_default", "language", "name", "uri")

    def __init__(self, uri, group_id, language, name, is_default):
        self.uri = uri
        self.group_id = group_id
        self.language = language
        self.name = name
        self.is_default = is_default


class _Key:
    __slots__ = ("iv", "method", "uri")

    def __init__(self, method, uri, iv):
        self.method = method
        self.uri = uri
        self.iv = iv


# -----------------------------------------------------------------------------
# HTTP
# -----------------------------------------------------------------------------

_thread_local = threading.local()


def _session():
    """One niquests session per worker thread."""
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = niquests.Session()
        _thread_local.session = session
    from ...config import GLOBAL_SESSION

    session.cookies.update(GLOBAL_SESSION.cookies)
    return session


def _default_headers(headers):
    merged = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        merged.update(headers)
    return merged


def _fetch_text(url, headers):
    resp = _session().get(url, headers=headers, timeout=SEGMENT_TIMEOUT)
    resp.raise_for_status()
    return resp.text


class _Throttle:
    """Holds back all segment workers of one host once it asks for less.

    A refusal pauses every worker and halves the number of requests allowed at
    the same time; a run of good answers raises it again step by step.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._limit = MAX_CONCURRENCY
        self._active = 0
        self._not_before = 0.0
        self._refusals = 0
        self._good = 0

    def acquire(self, check_cancelled):
        while True:
            check_cancelled()
            with self._cond:
                pause = self._not_before - time.monotonic()
                if pause <= 0 and self._active < self._limit:
                    self._active += 1
                    return
                self._cond.wait(min(pause, 1) if pause > 0 else 1)

    def wait_time(self):
        """Seconds until a request may start, 0 when it may right now."""
        with self._cond:
            pause = max(0.0, self._not_before - time.monotonic())
            return pause if self._active < self._limit else max(pause, 1.0)

    def release(self):
        with self._cond:
            self._active -= 1
            self._cond.notify_all()

    def answered(self):
        with self._cond:
            self._refusals = 0
            self._good += 1
            if self._good >= 25 and self._limit < MAX_CONCURRENCY:
                self._good = 0
                self._limit += 1

    def refused(self, retry_after):
        """Note a refusal; called while the request still counts as active."""
        with self._cond:
            now = time.monotonic()
            if now < self._not_before:
                return  # sent before the pause began, already accounted for
            self._refusals += 1
            self._good = 0
            self._limit = max(1, min(self._limit, self._active) // 2)
            delay = retry_after or 5 * 2 ** min(self._refusals - 1, 4)
            delay = min(delay, THROTTLE_MAX_DELAY)
            self._not_before = now + delay
            logger.debug(
                f"[HLS] host asks for fewer requests: {delay:.0f} s pause, "
                f"then {self._limit} at a time"
            )


_throttles = {}
_throttles_lock = threading.Lock()


def _throttle_for(url):
    host = urlsplit(url).netloc
    with _throttles_lock:
        return _throttles.setdefault(host, _Throttle())


def _retry_after(resp):
    """Seconds from a Retry-After header, 0 when absent or given as a date."""
    try:
        return max(0, int(resp.headers.get("Retry-After") or 0))
    except (TypeError, ValueError):
        return 0


def check_complete(response, content):
    """Raise when fewer bytes arrived than the server announced.

    A segment cut short loses frames, and not the same amount of picture and
    sound, so the two slip apart from there on.
    """
    headers = getattr(response, "headers", None) or {}
    if (headers.get("Content-Encoding") or "identity").lower() != "identity":
        return  # the header counts the compressed bytes
    try:
        expected = int(headers["Content-Length"])
    except (KeyError, TypeError, ValueError):
        return
    if len(content) != expected:
        raise ValueError(f"truncated segment: {len(content)} of {expected} bytes")


def _fetch_bytes(url, headers):
    """Fetch a URL, retrying transient failures and waiting out throttling."""
    throttle = _throttle_for(url)
    check_cancelled = getattr(_thread_local, "check_cancelled", None) or (lambda: None)
    last_error = None
    attempt = 0
    give_up = None
    while attempt < SEGMENT_RETRIES:
        throttle.acquire(check_cancelled)
        refused = False
        try:
            resp = _session().get(url, headers=headers, timeout=SEGMENT_TIMEOUT)
            if resp.status_code in THROTTLE_CODES:
                refused = True
                throttle.refused(_retry_after(resp))
            resp.raise_for_status()
            content = resp.content
            if not content:
                raise ValueError("empty response body")
            check_complete(resp, content)
            throttle.answered()
            return content
        except Exception as err:
            last_error = err
        finally:
            throttle.release()
        if refused:
            now = time.monotonic()
            give_up = give_up or now + THROTTLE_PATIENCE
            if now >= give_up:
                break
            continue
        attempt += 1
        if attempt < SEGMENT_RETRIES:
            time.sleep(2 ** (attempt - 1))
    raise RuntimeError(f"failed to fetch {url}: {last_error}") from last_error


# -----------------------------------------------------------------------------
# Playlist parsing
# -----------------------------------------------------------------------------


def _parse_master_playlist(text, base_url):
    """Return (variants, renditions) from a master playlist."""
    variants = []
    renditions = []
    lines = [line.strip() for line in text.splitlines()]

    for index, line in enumerate(lines):
        if line.startswith("#EXT-X-MEDIA:"):
            attrs = _parse_attributes(line)
            if attrs.get("TYPE") != "AUDIO":
                continue
            uri = attrs.get("URI")
            renditions.append(
                _Rendition(
                    uri=urljoin(base_url, uri) if uri else None,
                    group_id=attrs.get("GROUP-ID", ""),
                    language=attrs.get("LANGUAGE", ""),
                    name=attrs.get("NAME", ""),
                    is_default=attrs.get("DEFAULT", "").upper() == "YES",
                )
            )
        elif line.startswith("#EXT-X-STREAM-INF:"):
            attrs = _parse_attributes(line)
            # The URI is on the next non-comment line
            uri = None
            for candidate in lines[index + 1 :]:
                if candidate and not candidate.startswith("#"):
                    uri = candidate
                    break
            if not uri:
                continue
            try:
                bandwidth = int(attrs.get("BANDWIDTH", "0"))
            except ValueError:
                bandwidth = 0
            variants.append(
                _Variant(
                    uri=urljoin(base_url, uri),
                    bandwidth=bandwidth,
                    audio_group=attrs.get("AUDIO", ""),
                )
            )

    return variants, renditions


def _best_variant(variants):
    """Pick the highest-bandwidth variant of a master playlist."""
    return max(variants, key=lambda item: item.bandwidth)


class AudioLanguageMissing(RuntimeError):
    """The stream has audio tracks, but not in the wanted language."""


def _states_language(rendition):
    """Whether a track says which language it is, in its tag or its name."""
    if (rendition.language or "").strip().lower() not in _NEUTRAL_LANGUAGES:
        return True
    return not _NEUTRAL_NAME.fullmatch(rendition.name or "")


def _select_audio_rendition(renditions, group_id, preferred_lang):
    """Pick the audio rendition matching `preferred_lang`, else the default.

    Returns None when the variant carries its audio inline, which is the case
    whenever it declares no AUDIO group — the renditions then belong to other
    variants and must not be mixed in.
    """
    if not group_id:
        return None

    candidates = [
        rendition
        for rendition in renditions
        if rendition.uri and rendition.group_id == group_id
    ]
    if not candidates:
        return None

    prefixes = _LANG_PREFIXES.get(preferred_lang, ())
    hints = _LANG_NAME_HINTS.get(preferred_lang, ())

    if prefixes:
        for rendition in candidates:
            language = (rendition.language or "").lower()
            if language and language.startswith(prefixes):
                return rendition
        for rendition in candidates:
            name = (rendition.name or "").lower()
            if any(hint in name for hint in hints):
                return rendition
        if any(_states_language(r) for r in candidates):
            # The tracks say which language they are and none is the wanted
            # one: never store another language under the wanted tag.
            raise AudioLanguageMissing(
                f"no {preferred_lang} audio track in the stream "
                f"({', '.join(r.language or r.name for r in candidates)})"
            )

    for rendition in candidates:
        if rendition.is_default:
            return rendition

    return candidates[0]


def _has_endlist(text):
    return any(line.strip() == "#EXT-X-ENDLIST" for line in text.splitlines())


def _parse_media_playlist(text, base_url):
    """Return (segments, init_uri) where each segment is (uri, key, sequence)."""
    if not _has_endlist(text):
        raise HLSUnsupported("live playlist (no EXT-X-ENDLIST)")

    segments = []
    init_uri = None
    spliced = False
    current_key = None
    sequence = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                sequence = int(line.split(":", 1)[1])
            except ValueError:
                sequence = 0

        elif line.startswith(BYTE_RANGE_TAG):
            raise HLSUnsupported("byte-range segments")

        elif line.startswith("#EXT-X-MAP:"):
            attrs = _parse_attributes(line)
            uri = attrs.get("URI")
            if not uri:
                raise HLSUnsupported("EXT-X-MAP without URI")
            if "BYTERANGE" in attrs:
                raise HLSUnsupported("byte-range init segment")
            uri = urljoin(base_url, uri)
            if init_uri not in (None, uri):
                # Only one init segment ends up in the joined file
                raise HLSUnsupported("playlist switches its init segment")
            init_uri = uri

        elif line == "#EXT-X-DISCONTINUITY":
            spliced = True

        elif line.startswith("#EXT-X-KEY:"):
            attrs = _parse_attributes(line)
            method = attrs.get("METHOD", "NONE").upper()
            if method == "NONE":
                current_key = None
            elif method == "AES-128":
                uri = attrs.get("URI")
                if not uri:
                    raise HLSUnsupported("AES-128 key without URI")
                current_key = _Key(method, urljoin(base_url, uri), attrs.get("IV"))
            else:
                raise HLSUnsupported(f"encryption method {method}")

        elif not line.startswith("#"):
            segments.append((urljoin(base_url, line), current_key, sequence))
            sequence += 1

    if not segments:
        raise HLSUnsupported("playlist contains no segments")
    if spliced and init_uri:
        # FFmpeg evens out such timestamp jumps in MPEG-TS, but not in MP4
        raise HLSUnsupported("fMP4 playlist splices timelines")

    return segments, init_uri


# -----------------------------------------------------------------------------
# Decryption
# -----------------------------------------------------------------------------


def playlist_seconds(url, headers):
    """How long the stream says it is, None when that cannot be read."""
    try:
        headers = _default_headers(headers)
        text = _fetch_text(url, headers)
        if "#EXT-X-STREAM-INF" in text:
            variants, _ = _parse_master_playlist(text, url)
            if not variants:
                return None
            text = _fetch_text(_best_variant(variants).uri, headers)
        if not _has_endlist(text):
            return None
        return sum(float(n) for n in re.findall(r"#EXTINF:\s*([\d.]+)", text)) or None
    except Exception as exc:
        logger.debug("[HLS] length of the playlist unknown: %s", exc)
        return None


def _decrypt_segment(data, key_bytes, iv_bytes):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    decryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes)).decryptor()
    plain = decryptor.update(data) + decryptor.finalize()

    # HLS pads each segment with PKCS7, but not every encoder does.
    if plain:
        pad = plain[-1]
        if 1 <= pad <= 16 and plain[-pad:] == bytes([pad]) * pad:
            return plain[:-pad]
    return plain


def _resolve_iv(key, sequence):
    if key.iv:
        raw = key.iv.lower().removeprefix("0x")
        return bytes.fromhex(raw.zfill(32))
    return b"\x00" * 8 + struct.pack(">Q", sequence)


# -----------------------------------------------------------------------------
# Progress reporting
# -----------------------------------------------------------------------------


def _common():
    """Resolve the sibling module lazily — it imports this one at load time."""
    from . import common

    return common


def _publish_progress(**fields):
    module = _common()
    with module._ffmpeg_progress_lock:
        module._ffmpeg_progress.update(**fields)


class _ProgressTracker:
    def __init__(self, total_segments, label):
        self.total = total_segments
        self.label = label
        self.done = 0
        self.bytes_written = 0
        self._common = _common()
        self._last_bytes = 0
        self._last_tick = time.monotonic()
        # each playlist (video, then audio) is its own file with its own clock
        self._started = self._last_tick
        self._bandwidth = ""

    def advance(self, chunk_size):
        self.done += 1
        self.bytes_written += chunk_size

        now = time.monotonic()
        elapsed = now - self._last_tick
        if elapsed > 0.5:
            self._bandwidth = (
                self._common._format_bandwidth(
                    self.bytes_written - self._last_bytes, elapsed
                )
                or self._bandwidth
            )
            self._last_bytes = self.bytes_written
            self._last_tick = now

        percent = round(self.done / self.total * 100, 1) if self.total else 0.0
        counter = f"{self.done}/{self.total}"

        with self._common._ffmpeg_progress_lock:
            self._common._ffmpeg_progress.update(
                percent=percent,
                time=f"{counter} segments",
                speed="",
                bandwidth=self._bandwidth,
                active=True,
                bytes_done=self.bytes_written,
                bytes_total=None,
                started=self._started,
            )

        self._common._print_cli_progress(percent, counter, self._bandwidth, self.label)


# -----------------------------------------------------------------------------
# Download
# -----------------------------------------------------------------------------


def _download_playlist(
    playlist_url, headers, temp_prefix, suffix, tracker_factory, text=None
):
    """Fetch every segment of a media playlist, in order, into one file.

    Returns the path written. The extension reflects the segment container so
    FFmpeg picks the right demuxer: `.mp4` for fMP4 (an EXT-X-MAP init segment
    is present), `.ts` for MPEG-TS.
    """
    common = _common()
    queue_id = common._download_queue_id()
    cancelled = threading.Event()

    def check_cancelled():
        if queue_id is not None and (
            cancelled.is_set() or common._force_cancel_requested(queue_id)
        ):
            cancelled.set()
            raise common.DownloadCancelled("Download cancelled")

    # A worker waiting out a throttled host still has to notice a cancel.
    _thread_local.check_cancelled = check_cancelled
    check_cancelled()
    if text is None:
        text = _fetch_text(playlist_url, headers)
    if "#EXT-X-STREAM-INF" in text:
        raise HLSUnsupported("expected a media playlist, got a master playlist")

    segments, init_uri = _parse_media_playlist(text, playlist_url)
    output_path = temp_prefix.with_suffix(f"{suffix}{'.mp4' if init_uri else '.ts'}")
    tracker = tracker_factory(len(segments))
    concurrency = get_concurrency()

    key_cache = {}
    key_cache_lock = threading.Lock()

    def _key_bytes(uri):
        with key_cache_lock:
            if uri in key_cache:
                return key_cache[uri]
        check_cancelled()
        data = _fetch_bytes(uri, headers)
        if len(data) != 16:
            raise HLSUnsupported(f"AES key has {len(data)} bytes, expected 16")
        with key_cache_lock:
            key_cache[uri] = data
        return data

    def _fetch_segment(segment):
        _thread_local.check_cancelled = check_cancelled
        check_cancelled()
        uri, key, sequence = segment
        try:
            data = _fetch_bytes(uri, headers)
        except RuntimeError as exc:
            # Only a "not found" says the part is gone. A dropped connection or
            # a refusal passes, and FFmpeg may get through. The first one failing
            # may as well be this downloader's own fault.
            answer = getattr(exc.__cause__, "response", None)
            if (
                uri == segments[0][0]
                or getattr(answer, "status_code", None) not in GONE_CODES
            ):
                raise
            raise SegmentMissing(str(exc)) from exc
        if key is None:
            return data
        return _decrypt_segment(data, _key_bytes(key.uri), _resolve_iv(key, sequence))

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "wb") as handle:
        if init_uri:
            check_cancelled()
            handle.write(_fetch_bytes(init_uri, headers))

        if concurrency == 1:
            for segment in segments:
                chunk = _fetch_segment(segment)
                handle.write(chunk)
                tracker.advance(len(chunk))
            check_cancelled()
            return output_path

        # Keep a bounded window of in-flight segments so memory stays flat
        # regardless of how many segments the playlist has.
        window = concurrency * 2
        pending = deque()
        next_index = 0

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            while next_index < len(segments) and len(pending) < window:
                pending.append(pool.submit(_fetch_segment, segments[next_index]))
                next_index += 1

            try:
                while pending:
                    chunk = pending.popleft().result()
                    if cancelled.is_set():
                        check_cancelled()
                    handle.write(chunk)
                    tracker.advance(len(chunk))
                    if next_index < len(segments):
                        pending.append(
                            pool.submit(_fetch_segment, segments[next_index])
                        )
                        next_index += 1
                check_cancelled()
            except BaseException:
                for future in pending:
                    future.cancel()
                raise

    return output_path


def download_hls_parallel(
    stream_url,
    temp_prefix,
    headers=None,
    preferred_audio_lang=None,
    label="",
):
    """Download an HLS stream into local files ready for an FFmpeg remux.

    Returns a list of paths: `[video]` for a muxed stream, or
    `[video, audio]` when the playlist carries audio as a separate rendition.

    Raises `HLSUnsupported` when the playlist needs features this downloader
    does not implement — callers should fall back to plain FFmpeg then.
    """
    if get_concurrency() == 1:
        raise HLSUnsupported("parallel HLS download disabled")

    temp_prefix = Path(temp_prefix).expanduser()
    headers = _default_headers(headers)

    video_text = _fetch_text(stream_url, headers)
    if not video_text.lstrip().startswith("#EXTM3U"):
        raise HLSUnsupported("response is not an m3u8 playlist")

    video_playlist = stream_url
    audio_playlist = None

    if "#EXT-X-STREAM-INF" in video_text:
        variants, renditions = _parse_master_playlist(video_text, stream_url)
        if not variants:
            raise HLSUnsupported("master playlist has no variants")

        variant = _best_variant(variants)
        video_playlist = variant.uri
        video_text = None

        rendition = _select_audio_rendition(
            renditions, variant.audio_group, preferred_audio_lang
        )
        if rendition is not None:
            audio_playlist = rendition.uri
            logger.debug(
                f"[HLS] separate audio rendition: {rendition.name or rendition.language}"
            )
    elif not _has_endlist(video_text):
        # A growing playlist may have finished by the time we read it again.
        video_text = None

    return _download_hls_playlists(
        video_playlist, audio_playlist, temp_prefix, headers, label, video_text
    )


def _download_hls_playlists(
    video_playlist, audio_playlist, temp_prefix, headers, label, video_text=None
):
    """Fetch resolved video and audio playlists, cleaning up on failure."""
    written = []
    try:
        _publish_progress(percent=0.0, time="", speed="", bandwidth="", active=True)

        def _video_tracker(total):
            return _ProgressTracker(total, label)

        written.append(
            _download_playlist(
                video_playlist,
                headers,
                temp_prefix,
                ".hls_video",
                _video_tracker,
                video_text,
            )
        )

        if audio_playlist:

            def _audio_tracker(total):
                return _ProgressTracker(total, f"{label} (audio)" if label else "audio")

            written.append(
                _download_playlist(
                    audio_playlist, headers, temp_prefix, ".hls_audio", _audio_tracker
                )
            )

        return written
    except Exception:
        cleanup_temp_files(temp_prefix)
        raise
    finally:
        _publish_progress(percent=0.0, time="", speed="", bandwidth="", active=False)


def cleanup_temp_files(temp_prefix):
    """Remove any partial files a previous HLS attempt may have left behind."""
    temp_prefix = Path(temp_prefix).expanduser()
    for suffix in (
        ".hls_video.ts",
        ".hls_video.mp4",
        ".hls_audio.ts",
        ".hls_audio.mp4",
    ):
        temp_prefix.with_suffix(suffix).unlink(missing_ok=True)
