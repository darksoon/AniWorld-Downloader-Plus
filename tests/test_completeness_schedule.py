"""The whole library is checked again on its own once a week."""

from datetime import datetime, timedelta

import pytest

from aniworld_plus.web import completeness

NIGHT = datetime(2026, 12, 24, 3, 0).astimezone()
NOON = datetime(2026, 12, 24, 12, 0).astimezone()


def report(monkeypatch, now, finished, full=None):
    data = {"results": [], "finished_at": (now - timedelta(days=finished)).isoformat()}
    if full is not None:
        data["full_at"] = (now - timedelta(days=full)).isoformat()
    monkeypatch.setitem(completeness._state, "report", data)
    monkeypatch.setitem(completeness._state, "running", False)


@pytest.mark.parametrize(
    ("now", "finished", "full", "due"),
    [
        (NIGHT, 7.1, None, True),
        (NIGHT, 6.9, None, False),
        (NOON, 7.1, None, False),  # waits for the night
        (NOON, 8.1, None, True),  # but not longer than a day
        (NIGHT, 2, 8, True),  # one library was checked since
        (NIGHT, 0.5, 8, False),  # cancelled or checked today
    ],
)
def test_when_a_check_is_due(monkeypatch, now, finished, full, due):
    report(monkeypatch, now, finished, full)
    assert completeness.check_due(now) is due


def test_never_before_the_first_check_or_when_switched_off(monkeypatch):
    monkeypatch.setitem(completeness._state, "report", None)
    monkeypatch.setitem(completeness._state, "running", False)
    monkeypatch.setattr(completeness, "_load_report", lambda: None)
    assert completeness.check_due(NIGHT) is False
    report(monkeypatch, NIGHT, 30)
    assert completeness.check_due(NIGHT) is True
    monkeypatch.setenv("ANIWORLD_COMPLETENESS_DAYS", "0")
    assert completeness.check_due(NIGHT) is False


def test_a_partial_run_keeps_the_time_of_the_full_one(monkeypatch):
    monkeypatch.setattr(completeness, "_title_folders", lambda roots=None: [])
    monkeypatch.setattr(completeness, "_root_sites", dict)
    full = completeness.run_check()
    assert full["full_at"] == full["finished_at"]
    completeness._state["report"]["full_at"] = "2026-12-01T00:00:00+00:00"
    assert completeness.run_check(path_ids=[1])["full_at"].startswith("2026-12-01")


def test_a_run_that_cannot_begin_is_not_shown_as_running(monkeypatch):
    monkeypatch.setattr(completeness, "_START_WAIT", 0)
    monkeypatch.setitem(completeness._state, "running", False)
    completeness.mark_started()
    with completeness._run_lock:  # a single title is being checked
        completeness.run_started()
    assert completeness.is_running() is False
