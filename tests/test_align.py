"""Fitting the sound of one dub to the picture of another."""

import shutil
import subprocess
import wave

import pytest

from aniworld_plus.extractors.common import ProviderUnavailable
from aniworld_plus.models.common import align, common
from aniworld_plus.web.error_explain import explain

RATE = align.RATE


@pytest.mark.parametrize(
    ("shifts", "fit"),
    [
        ([(0.5, 9)] * 6, align.Fit(True, 0.5)),
        ([(0.5, 9)] * 3 + [(0.45, 5)] * 3, align.Fit(True, 0.5)),
        # one unclear spot does not count, one clear spot elsewhere does
        ([(0.5, 9)] * 6 + [(-7.0, 1.2)], align.Fit(True, 0.5)),
        ([(0.5, 9)] * 6 + [(-7.0, 6)], align.Fit(False)),
        ([(0.0, 9)] * 4 + [(4.0, 9)] * 4, align.Fit(False)),
        ([(0.5, 9)] * 3, align.UNKNOWN),
        ([], align.UNKNOWN),
    ],
)
def test_verdict(shifts, fit):
    assert align.judge(shifts) == fit


def _track(seconds, seed):
    """Music that both versions share, and a voice only this one has."""
    numpy = pytest.importorskip("numpy")
    shared, own = numpy.random.default_rng(1), numpy.random.default_rng(seed)
    size = seconds * RATE

    def bursts(random, loud):
        level = numpy.repeat(random.random(size // 800 + 1) ** 3, 800)[:size]
        return random.normal(0, loud, size) * level

    return bursts(shared, 3000) + bursts(own, 4000)


def _save(path, sound):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(sound.clip(-32000, 32000).astype("<i2").tobytes())
    return path


@pytest.fixture
def tracks(tmp_path, monkeypatch):
    """Two dubs of 100 seconds, compared in shorter pieces than real ones."""
    monkeypatch.setattr(align, "PIECE", 10)
    monkeypatch.setattr(align, "REACH", 5)
    if not shutil.which("ffmpeg"):
        pytest.skip("needs FFmpeg")
    numpy = pytest.importorskip("numpy")
    here, there = _track(100, 2), _track(100, 3)

    def make(change):
        return (
            _save(tmp_path / "here.wav", here),
            _save(tmp_path / "there.wav", change(numpy, there)),
        )

    return make


def _late(seconds):
    return lambda numpy, sound: numpy.concatenate(
        [numpy.zeros(int(seconds * RATE)), sound]
    )


def test_a_steady_shift_is_measured(tracks):
    for seconds in (0, 1.7):
        fit = align.measure(*tracks(_late(seconds)), 100)
        assert fit.same_cut and fit.offset == pytest.approx(seconds, abs=0.02)
    early = align.measure(*tracks(lambda numpy, sound: sound[3 * RATE :]), 97)
    assert early.same_cut and early.offset == pytest.approx(-3, abs=0.02)


def test_a_scene_missing_in_the_middle_is_noticed(tracks):
    files = tracks(
        lambda numpy, sound: numpy.concatenate([sound[: 45 * RATE], sound[48 * RATE :]])
    )
    assert align.measure(*files, 97).same_cut is False


def test_another_episode_is_not_called_the_same(tracks):
    numpy = pytest.importorskip("numpy")
    other = numpy.random.default_rng(9).normal(0, 3000, 100 * RATE)
    assert not align.measure(*tracks(lambda *_: other), 100).same_cut


def test_without_numpy_nothing_is_claimed(monkeypatch):
    monkeypatch.setattr(align, "available", lambda: False)
    assert align.measure("a", "b", 1400) == align.UNKNOWN


def _lengths(monkeypatch, have, new, fit):
    monkeypatch.setattr(
        common, "_media_time", lambda path, field: {"have": have, "new": new}[path]
    )
    monkeypatch.setattr(align, "measure", lambda *_: fit)


def test_a_different_cut_of_the_same_length_is_refused(monkeypatch):
    _lengths(monkeypatch, 1400.0, 1400.0, align.Fit(False))
    with pytest.raises(ProviderUnavailable) as caught:
        common._fitted_audio("have", "new", 0.0)
    assert "cut_differs" in str(explain(str(caught.value)))


def test_without_a_verdict_the_lengths_decide(monkeypatch):
    _lengths(monkeypatch, 1400.0, 1430.0, align.UNKNOWN)
    with pytest.raises(ProviderUnavailable):
        common._fitted_audio("have", "new", 0.0)
    _lengths(monkeypatch, 1400.0, 1401.0, align.UNKNOWN)
    common._fitted_audio("have", "new", 0.0)


@pytest.mark.parametrize("seconds", [2.5, -1.5])
def test_the_added_track_runs_in_time(tracks, tmp_path, seconds):
    """Mux it the way a download does, then measure the result again."""
    here, there = tracks(
        _late(seconds) if seconds > 0 else lambda numpy, s: s[int(-seconds * RATE) :]
    )
    video, sound, out = (tmp_path / n for n in ("have.mkv", "new.mkv", "out.mkv"))
    run = ["ffmpeg", "-v", "error", "-y"]
    subprocess.run(
        [
            *(*run, "-f", "lavfi", "-i", "color=s=64x64:r=5:d=100", "-i", str(here)),
            *("-c:a", "aac", "-ar", "48000", "-shortest", str(video)),
        ],
        check=True,
    )
    subprocess.run(
        [*run, "-i", str(there), "-c:a", "aac", "-ar", "48000", str(sound)], check=True
    )
    inputs = [common.ffmpeg.input(str(video)), common._fitted_audio(video, sound, 0.0)]
    common.ffmpeg.output(
        inputs[0]["v"], inputs[1]["a"], inputs[0]["a"], str(out), c="copy"
    ).run(quiet=True)
    assert common._media_time(out, "start_time") < 0.05  # the picture starts at once
    fit = align.measure(video, out, 98)
    assert fit.same_cut and abs(fit.offset) < 0.03
