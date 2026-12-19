"""Size and time-left numbers on the queue's running card.

The card shows "1.24 GB / ~2.00 GB" and "~2 min 41 s remaining". Both come
from the progress snapshot and must be None while they cannot be told yet.
"""

import pytest

from aniworld_plus.models.common import common
from aniworld_plus.models.common.common import (
    _parse_speed_multiplier,
    _progress_estimates,
    estimate_remaining_seconds,
    estimate_total_bytes,
    get_ffmpeg_progress,
)
from aniworld_plus.web import completeness, db

GB = 1024**3


# ---------------------------------------------------------------------------
# Projected size
# ---------------------------------------------------------------------------
def test_the_total_is_projected_from_the_fraction_done():
    assert estimate_total_bytes(int(1.24 * GB), 0.62) == pytest.approx(2 * GB, rel=1e-6)


@pytest.mark.parametrize("bytes_done", [None, 0])
def test_no_bytes_means_no_total(bytes_done):
    assert estimate_total_bytes(bytes_done, 0.5) is None


@pytest.mark.parametrize("fraction", [None, 0.0, 0.01])
def test_the_first_moments_give_no_total(fraction):
    """1% of a file is too little to project the rest from."""
    assert estimate_total_bytes(10_000_000, fraction) is None


def test_a_finished_file_is_its_own_total():
    assert estimate_total_bytes(5_000, 1.0) == 5_000


# ---------------------------------------------------------------------------
# Time left
# ---------------------------------------------------------------------------
def test_time_left_uses_the_media_time_and_ffmpeg_speed():
    # 24 min episode, 10 min in, running at 2x: 14 min of media / 2 = 7 min
    assert (
        estimate_remaining_seconds(
            10 / 24, 300, media_pos=600, media_total=1440, speed_x=2.0
        )
        == 420
    )


def test_time_left_falls_back_to_elapsed_over_fraction():
    # a quarter done after 60 s: three more quarters take 180 s
    assert estimate_remaining_seconds(0.25, 60) == 180


def test_an_exact_size_uses_the_average_byte_rate():
    # 100 MB of 400 MB in 20 s: 300 MB more at 5 MB/s
    mb = 1024 * 1024
    assert (
        estimate_remaining_seconds(0.25, 20, bytes_done=100 * mb, bytes_total=400 * mb)
        == 60
    )


@pytest.mark.parametrize("elapsed", [None, 0, 4.9])
def test_no_time_left_in_the_first_seconds(elapsed):
    assert estimate_remaining_seconds(0.5, elapsed) is None


def test_no_time_left_before_two_percent():
    assert estimate_remaining_seconds(0.01, 120) is None


def test_no_time_left_without_any_measure_of_progress():
    assert estimate_remaining_seconds(None, 60) is None


def test_a_finished_file_has_nothing_left():
    assert estimate_remaining_seconds(1.0, 60) == 0


def test_a_speed_without_a_duration_falls_back_to_the_fraction():
    assert estimate_remaining_seconds(0.5, 30, media_pos=100, speed_x=2.0) == 30


@pytest.mark.parametrize(
    "raw,expected",
    [("1.8x", 1.8), ("12x", 12.0), ("N/A", None), ("", None), ("0x", None)],
)
def test_ffmpeg_speed_is_read_as_a_multiplier(raw, expected):
    assert _parse_speed_multiplier(raw) == expected


# ---------------------------------------------------------------------------
# The snapshot the queue polls
# ---------------------------------------------------------------------------
def test_estimates_are_marked_as_such():
    raw = {"active": True, "started": 0.0, "percent": 50.0, "bytes_done": 1000}
    fields = _progress_estimates(raw, 60.0)
    assert fields["bytes_done"] == 1000
    assert fields["bytes_total"] == 2000
    assert fields["bytes_total_exact"] is False
    assert fields["eta_seconds"] == 60
    assert fields["elapsed_seconds"] == 60


def test_a_known_size_is_exact():
    raw = {
        "active": True,
        "started": 0.0,
        "percent": 25.0,
        "bytes_done": 100,
        "bytes_total": 400,
    }
    fields = _progress_estimates(raw, 10.0)
    assert fields["bytes_total"] == 400
    assert fields["bytes_total_exact"] is True
    assert fields["eta_seconds"] == 30


def test_an_idle_snapshot_has_no_numbers():
    raw = {"active": False, "started": None, "percent": 0.0, "bytes_done": 9}
    fields = _progress_estimates(raw, 10.0)
    assert fields == {
        "bytes_done": None,
        "bytes_total": None,
        "bytes_total_exact": False,
        "eta_seconds": None,
        "elapsed_seconds": None,
    }


def test_the_snapshot_carries_the_new_fields_but_not_the_clock():
    progress = get_ffmpeg_progress()
    for field in ("bytes_done", "bytes_total", "bytes_total_exact", "eta_seconds"):
        assert field in progress
    assert "started" not in progress


def test_the_queue_endpoint_reports_size_and_time_left(client, queue_item, monkeypatch):
    queue_item("Naruto")
    monkeypatch.setattr(common.time, "monotonic", lambda: 1000.0)
    with common._ffmpeg_progress_lock:
        common._ffmpeg_progress.update(
            percent=62.0,
            active=True,
            started=900.0,
            bytes_done=int(1.24 * GB),
            media_pos=893.0,
            media_total=1440.0,
            speed_x=1.8,
        )
    try:
        progress = client.get("/api/queue?limit=25").get_json()["ffmpeg_progress"]
    finally:
        common._reset_ffmpeg_progress(active=False)

    assert progress["bytes_total"] == pytest.approx(2 * GB, rel=1e-3)
    assert progress["bytes_total_exact"] is False
    assert progress["eta_seconds"] == round((1440 - 893) / 1.8)


def test_starting_a_file_resets_the_numbers():
    with common._ffmpeg_progress_lock:
        common._ffmpeg_progress.update(bytes_done=5, bytes_total=9, speed_x=2.0)
    common._reset_ffmpeg_progress(active=True)
    try:
        progress = get_ffmpeg_progress()
        assert progress["bytes_done"] is None
        assert progress["bytes_total"] is None
        assert progress["speed_x"] is None
    finally:
        common._reset_ffmpeg_progress(active=False)


def test_the_hls_tracker_reports_bytes():
    from aniworld_plus.models.common.hls import _ProgressTracker

    tracker = _ProgressTracker(4, "")
    try:
        tracker.advance(1000)
        progress = get_ffmpeg_progress()
        assert progress["bytes_done"] == 1000
        assert progress["percent"] == 25.0
    finally:
        common._reset_ffmpeg_progress(active=False)


# ---------------------------------------------------------------------------
# Link from a queue row to its library title
# ---------------------------------------------------------------------------
def _report(monkeypatch, rows):
    monkeypatch.setitem(completeness._state, "report", {"results": rows})


def test_a_row_links_to_its_library_title(client, queue_item, monkeypatch):
    queue_id = queue_item("Naruto")
    url = db.get_queue_item(queue_id)["series_url"]
    _report(monkeypatch, [{"folder": "Naruto", "where": "Anime", "series_url": url}])
    item = client.get("/api/queue?limit=25").get_json()["items"][0]
    assert item["library"] == {"folder": "Naruto", "where": "Anime"}


def test_a_title_in_two_folders_is_not_linked(client, queue_item, monkeypatch):
    queue_id = queue_item("Naruto")
    url = db.get_queue_item(queue_id)["series_url"]
    _report(
        monkeypatch,
        [
            {"folder": "Naruto", "where": "Anime", "series_url": url},
            {"folder": "Naruto (2002)", "where": "", "series_url": url},
        ],
    )
    item = client.get("/api/queue?limit=25").get_json()["items"][0]
    assert item["library"] is None


def test_a_title_outside_the_library_is_not_linked(client, queue_item, monkeypatch):
    queue_item("Naruto")
    _report(monkeypatch, [{"folder": "Other", "series_url": "https://x/other"}])
    item = client.get("/api/queue?limit=25").get_json()["items"][0]
    assert item["library"] is None
