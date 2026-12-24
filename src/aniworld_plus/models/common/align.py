"""Does the sound of one version of an episode fit the picture of another?

Two dubs of an episode share the music and the noises, only the voices differ.
Comparing short pieces of both sound tracks therefore tells how far one of them
is shifted, and whether that shift stays the same from start to end.

Needs numpy, which is optional: without it ``measure`` just answers "unknown".
"""

from __future__ import annotations

import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from ...logger import get_logger

logger = get_logger(__name__)

RATE = 8000
PIECE = 40  # seconds compared at each spot
REACH = 20  # the largest shift that is found, in seconds
SPOTS = (0.06, 0.18, 0.3, 0.42, 0.54, 0.66, 0.78, 0.9)
FIRST_LOOK = (0.06, 0.3, 0.66, 0.9)  # enough when all of them are clear
READ_TIMEOUT = 120

# How much the best match stands out from the second best. Unrelated sound
# stays below 1.5, the same music reaches 3 to 40.
CLEAR = 2.0
MIN_CLEAR = 4  # spots needed for a verdict
STEADY = 0.15  # seconds the shift may vary, below what one sees on lips


class Fit(NamedTuple):
    """``offset``: seconds the sound is late. ``same_cut`` None means unknown."""

    same_cut: bool | None
    offset: float = 0.0


UNKNOWN = Fit(None)


def available():
    try:
        import numpy  # noqa: F401
    except ImportError:
        return False
    return True


def measure(picture, sound, length):
    """Compare the first audio track of two local files of ``length`` seconds."""
    if not available() or not length or length < 4 * PIECE:
        return UNKNOWN
    try:
        with ThreadPoolExecutor(2) as pool:
            found = list(
                pool.map(lambda spot: _shift_at(picture, sound, length * spot), SPOTS)
            )
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.info("align: %s could not be compared: %s", sound, exc)
        return UNKNOWN
    fit = judge([shift for shift in found if shift is not None])
    logger.info(
        "align: %s -> %s",
        " ".join("-" if s is None else f"{s[0]:+.2f}({s[1]:.1f})" for s in found),
        fit,
    )
    return fit


def judge(shifts):
    """The verdict on ``(shift, clarity)`` of several spots."""
    clear = sorted(shift for shift, clarity in shifts if clarity >= CLEAR)
    if len(clear) < MIN_CLEAR:
        return UNKNOWN
    middle = clear[len(clear) // 2]
    if any(abs(shift - middle) > STEADY for shift in clear):
        return Fit(False)
    return Fit(True, round(middle, 3))


def measure_tracks(path, track, length):
    """How late audio ``track`` of one file is compared to its first one.

    For checking many files: it runs with low priority and stops after four
    spots when those already agree.
    """
    if not available() or not length or length < 4 * PIECE:
        return UNKNOWN

    def look(spots):
        for spot in spots:
            shift = _shift_at(path, path, length * spot, track, gentle=True)
            if shift is not None:
                yield shift

    try:
        found = list(look(FIRST_LOOK))
        fit = judge(found)
        if not fit.same_cut:
            found += look(spot for spot in SPOTS if spot not in FIRST_LOOK)
            fit = judge(found)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.info("align: %s could not be compared: %s", path, exc)
        return UNKNOWN
    return fit


def _shift_at(picture, sound, second, track=0, gentle=False):
    second = max(REACH, second)
    here = _samples(picture, second, PIECE, gentle=gentle)
    there = _samples(sound, second - REACH, PIECE + 2 * REACH, track, gentle)
    if len(here) < PIECE * RATE // 2 or len(there) < len(here) + REACH * RATE:
        return None
    return compare(here, there)


def compare(here, there):
    """(seconds ``there`` is late, clarity); it starts REACH seconds earlier."""
    import numpy

    size = 1 << (len(here) + len(there)).bit_length()
    here, there = here - here.mean(), there - there.mean()
    cross = numpy.fft.rfft(there, size) * numpy.conj(numpy.fft.rfft(here, size))
    # Flatten the spectrum, or loud low tones would match almost anywhere
    match = numpy.fft.irfft(cross / (numpy.abs(cross) ** 0.7 + 1e-9), size)
    match = match[: 2 * REACH * RATE]
    best = int(match.argmax())
    if match[best] <= 0:  # silence
        return None
    others = numpy.abs(numpy.arange(len(match)) - best) > RATE // 20
    return best / RATE - REACH, float(match[best] / max(match[others].max(), 1e-12))


def _samples(path, start, seconds, track=0, gentle=False):
    import numpy

    done = subprocess.run(
        [
            *(("nice", "-n", "15") if gentle and shutil.which("nice") else ()),
            *("ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}"),
            *("-i", str(path), "-t", str(seconds), "-map", f"0:a:{track}"),
            # A track that starts late or has holes must keep its place in time
            *("-af", "aresample=async=1:first_pts=0"),
            *("-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"),
        ],
        capture_output=True,
        timeout=READ_TIMEOUT,
        check=False,
    )
    data = done.stdout[: len(done.stdout) // 2 * 2]
    return numpy.frombuffer(data, numpy.int16).astype(numpy.float32)
