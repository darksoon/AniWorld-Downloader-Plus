"""Parked episodes go on in portions, without ever opening a captcha."""

import json

import pytest

from aniworld_plus.models.common.http import CaptchaAhead, PlayerVerificationTimeout
from aniworld_plus.playwright import captcha
from aniworld_plus.web import db, mirror, portions, worker

EPS = [f"https://serienstream.to/serie/x/staffel-1/episode-{i}" for i in range(1, 6)]


@pytest.fixture
def clock(monkeypatch):
    now = [100000.0]
    monkeypatch.setattr(portions.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(portions, "_started", 0)
    for name in ("_not_before", "_empty", "_behind"):
        monkeypatch.setattr(portions, name, {})
    return now


@pytest.fixture
def site(client, monkeypatch, clock):
    """A site that hands out `left` episodes and then asks for a captcha."""
    state = {"left": 0, "windows": 0, "tried": [], "error": {}, "after": None}
    monkeypatch.setattr(worker, "_RETRY_PAUSE", 0)
    monkeypatch.setattr(worker.disk_guard, "check", lambda path: None)
    monkeypatch.setattr(mirror, "elsewhere", lambda episode, build: iter(()))

    class Provider:
        name = "SerienStream"

    class Episode:
        selected_provider = "VOE"

        def __init__(self, url):
            self.url = url

        def download(self):
            state["tried"].append(self.url)
            if self.url in state["error"]:
                raise RuntimeError(state["error"][self.url])
            if state["left"] <= 0:
                if getattr(captcha._local, "stop_before", False):
                    raise CaptchaAhead("A captcha is needed")
                state["windows"] += 1
                raise PlayerVerificationTimeout("Player verification timed out")
            state["left"] -= 1
            if state["after"]:
                state["after"]()

    monkeypatch.setattr(
        worker, "_build_episode", lambda url, *_: (Provider(), Episode(url))
    )
    return state


def _add(episodes=EPS, source="manual", title="X"):
    return db.add_to_queue(
        title, "https://s.to/serie/x", episodes, "German Dub", "VOE", source=source
    )


def _parked(**kwargs):
    qid = _add(**kwargs)
    db.park_episodes(db.get_queue_item(qid), kwargs.get("episodes", EPS), True)
    with db.session() as conn:
        conn.execute(
            "UPDATE download_queue SET parked_at = '2026-01-01 00:00:00' WHERE id = ?",
            (qid,),
        )
    return qid


def _portion():
    item = portions.claim()
    return worker._process(item) if item else None


def test_a_portion_takes_what_comes_and_keeps_the_rest_in_place(site, clock):
    qid = _parked()
    site["left"] = 2
    assert _portion() == "portion"
    item = db.get_queue_item(qid)
    assert item["status"] == "queued" and item["parked"]
    assert json.loads(item["episodes"]) == EPS[2:] and item["total_episodes"] == 3
    assert item["parked_at"] == "2026-01-01 00:00:00", "the bell reports it once"
    assert len(db.get_queue()) == 1
    assert site["tried"] == EPS[:3] and site["windows"] == 0

    site["left"] = 9
    assert _portion() is None, "not again before the hour is over"
    clock[0] += portions.INTERVAL
    assert _portion() == "completed"
    item = db.get_queue_item(qid)
    assert item["status"] == "completed" and not item["parked"]


def test_a_site_that_gives_nothing_is_asked_less_often(site, clock):
    first, second = _parked(), _parked(title="Y")
    assert _portion() == "parked"
    clock[0] += portions.INTERVAL
    assert _portion() is None
    clock[0] += portions.INTERVAL
    site["left"] = 1
    assert portions.claim()["id"] == second, "the other one gets a turn"
    assert db.get_queue_item(first)["parked"]


def test_somebody_elses_download_comes_first(site):
    qid = _parked()
    site["left"] = 5
    site["after"] = lambda: site.update(after=None) or _add(title="new")
    assert _portion() == "portion"
    assert json.loads(db.get_queue_item(qid)["episodes"]) == EPS[1:]
    assert portions.claim()["id"] == qid, "nothing was asked, so it goes right on"


def test_a_failure_waits_along_while_the_site_wants_a_captcha(site):
    qid = _parked()
    site["left"], site["error"] = 1, {EPS[0]: "HTTP 502"}
    assert _portion() == "portion"
    assert json.loads(db.get_queue_item(qid)["episodes"]) == [EPS[0], *EPS[2:]]


def test_a_site_in_trouble_ends_the_portion(site):
    qid = _parked()
    site["left"], site["error"] = 9, {EPS[1]: "429 Too Many Requests"}
    assert _portion() == "portion"
    assert site["tried"] == EPS[:2]
    assert json.loads(db.get_queue_item(qid)["episodes"]) == EPS[1:]


def test_autosync_parks_without_a_window(site):
    _add(source="autosync")
    site["left"] = 2
    assert worker._process(db.get_next_queued()) == "completed"
    assert site["windows"] == 0 and site["tried"] == EPS[:3]
    (rest,) = db.parked_items()
    assert json.loads(rest["episodes"]) == EPS[2:]


def test_a_person_still_gets_the_window(site):
    _add()
    assert worker._process(db.get_next_queued()) == "parked"
    assert site["windows"] == 2


def test_switched_off_everything_is_as_before(site, monkeypatch):
    monkeypatch.setenv("ANIWORLD_QUEUE_PORTIONS", "0")
    _parked()
    assert portions.claim() is None and portions.next_times() == {}
    _add(source="autosync")
    worker._process(db.get_next_queued())
    assert site["windows"] == 2


def test_a_restart_in_the_middle_keeps_it_parked(site):
    qid = _parked()
    portions.claim()
    assert db.get_running()["id"] == qid
    db.reset_stale_running()
    assert [i["id"] for i in db.parked_items()] == [qid]


def test_swaps_and_repairs_of_several_episodes_are_left_alone(site):
    _parked(source="repair")
    assert portions.claim() is None
    single = _parked(source="upgrade", episodes=EPS[:1])
    assert portions.claim()["id"] == single


def test_a_missing_disk_leaves_it_parked(site, monkeypatch):
    qid = _parked()
    monkeypatch.setattr(worker, "_wait_for_room", lambda *_: "not there")
    assert _portion() == "parked"
    assert [i["id"] for i in db.parked_items()] == [qid]


def test_the_queue_says_when_it_goes_on(site, client):
    _parked()
    site["left"] = 1
    _portion()
    (item,) = client.get("/api/queue?limit=5").get_json()["items"]
    assert item["portion_in"] == portions.INTERVAL
