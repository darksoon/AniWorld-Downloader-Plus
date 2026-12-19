"""Pause button, daily window and throttle back-off for the queue."""

from datetime import datetime

import pytest

from aniworld_plus.web import queue_pause


@pytest.fixture(autouse=True)
def clean_pause(monkeypatch, tmp_path):
    monkeypatch.setattr(queue_pause, "_path", lambda: tmp_path / "pause.json")
    monkeypatch.setattr(queue_pause, "_throttle_until", 0.0)


def _ts(hour, minute=0):
    return datetime(2026, 12, 16, hour, minute).timestamp()


def test_nothing_blocks_by_default():
    assert queue_pause.blocked() is None


def test_manual_pause_and_run_now():
    queue_pause.set_paused(True)
    assert queue_pause.blocked()["reason"] == "manual"
    queue_pause.run_now()
    assert queue_pause.blocked() is None


def test_window_over_midnight():
    queue_pause.set_window("23:00-07:00")
    assert queue_pause.blocked(_ts(23, 30)) is None
    assert queue_pause.blocked(_ts(3)) is None
    held = queue_pause.blocked(_ts(12))
    assert held["reason"] == "window"
    assert datetime.fromtimestamp(held["until"]).hour == 23


def test_window_same_day_and_validation():
    queue_pause.set_window("01:00-06:00")
    assert queue_pause.blocked(_ts(2)) is None
    assert queue_pause.blocked(_ts(6))["reason"] == "window"
    assert not queue_pause.valid_window("25:00-07:00")
    assert not queue_pause.valid_window("07:00-07:00")
    assert queue_pause.valid_window("")
    with pytest.raises(ValueError):
        queue_pause.set_window("nonsense")


def test_run_now_overrides_window_until_it_opens(monkeypatch):
    queue_pause.set_window("23:00-07:00")

    class Noon(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 16, 12, 0)

    monkeypatch.setattr(queue_pause, "datetime", Noon)
    queue_pause.run_now()
    assert queue_pause.blocked(_ts(12, 5)) is None
    # setting the window again drops the override
    queue_pause.set_window("23:00-07:00")
    assert queue_pause.blocked(_ts(12, 5))["reason"] == "window"


def test_throttle_detection_and_backoff():
    # the saved-login fallback is reported in the bell, it is not throttling
    assert not queue_pause.is_throttle_error(
        "VOE: serienstream.to did not return a hoster for the saved login."
    )
    assert queue_pause.is_throttle_error("HTTP 429 Too Many Requests")
    assert not queue_pause.is_throttle_error("Player verification timed out")
    assert queue_pause.throttle(0) == 300
    assert queue_pause.blocked()["reason"] == "throttle"
    assert queue_pause.throttle(9) == 1200


def test_pause_api(client):
    assert client.get("/api/queue/pause").get_json()["blocked"] is None
    res = client.post("/api/queue/pause", json={"paused": True})
    assert res.get_json()["blocked"]["reason"] == "manual"
    assert client.post("/api/queue/pause", json={"window": "xx"}).status_code == 400
    res = client.post("/api/queue/pause", json={"run_now": True, "window": ""})
    assert res.get_json()["blocked"] is None
    page = client.get("/api/queue?limit=5").get_json()
    assert "pause" in page


def test_worker_does_not_claim_while_paused(client, monkeypatch):
    from aniworld_plus.web import db, worker

    db.add_to_queue("X", "https://s.to/serie/x", ["e1"], "German Dub", "VOE")
    queue_pause.set_paused(True)
    calls = []
    monkeypatch.setattr(worker, "_claim_next", lambda: calls.append(1))
    monkeypatch.setattr(worker, "_after_item", lambda status, finished: finished)

    def stop(_seconds):
        raise SystemExit

    monkeypatch.setattr(worker.time, "sleep", stop)
    with pytest.raises(SystemExit):
        worker._run()
    assert calls == []


@pytest.mark.parametrize(
    "text",
    [
        "HTTP 429",
        "Server answered status 429",
        "status_code=429",
        "429 Client Error: Too Many Requests for url: https://x",
        "HTTP/1.1 429",
        "error 429 from hoster",
    ],
)
def test_429_counts_as_an_http_status(text):
    assert queue_pause.is_throttle_error(text)


@pytest.mark.parametrize(
    "text",
    [
        "Failed for https://s.to/serie/x/staffel-1/episode-429",
        "File one-piece-s01e429.mkv not found",
        "id 14290 failed",
    ],
)
def test_429_inside_a_title_or_url_is_not_throttling(text):
    assert not queue_pause.is_throttle_error(text)


@pytest.mark.parametrize("value", ["soon", [], {"a": 1}, "nan"])
def test_a_broken_override_in_the_file_is_ignored(tmp_path, value):
    import json

    (tmp_path / "pause.json").write_text(
        json.dumps({"paused": False, "window": "", "override_until": value})
    )
    assert queue_pause.state()["blocked"] is None
