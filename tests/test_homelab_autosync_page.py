"""The read-only data behind the Auto-Sync page and the captcha clock."""

import json

import pytest

from aniworld_plus.web import completeness, db


@pytest.fixture
def autosync_on(monkeypatch):
    monkeypatch.setenv("ANIWORLD_ENABLE_AUTOSYNC", "1")


def _report(*rows):
    return {
        "running": False,
        "report": {"finished_at": "2026-12-17T10:00:00+00:00", "results": list(rows)},
    }


FRIEREN = {
    "folder": "Frieren",
    "where": "Default",
    "matched_title": "Frieren: Beyond Journey's End",
    "series_url": "https://aniworld.to/anime/stream/frieren",
    "site": "aniworld",
    "autosync": True,
    "status": "incomplete",
    "missing": 3,
    "waiting": 1,
    "languages": ["German Dub"],
}


def test_the_series_list_is_404_while_autosync_is_off(client):
    assert client.get("/api/autosync/series").status_code == 404


def test_matched_titles_are_listed_with_their_cloud(
    client, autosync_on, monkeypatch, downloads
):
    off = {
        **FRIEREN,
        "folder": "Dandadan",
        "matched_title": "DAN DA DAN",
        "series_url": "https://aniworld.to/anime/stream/dan-da-dan",
        "autosync": False,
    }
    unmatched = {"folder": "Home videos", "where": "Default", "status": "no-match"}
    monkeypatch.setattr(completeness, "state", lambda: _report(FRIEREN, off, unmatched))
    db.add_autosync_exclusion(off["series_url"], "DAN DA DAN")
    monkeypatch.setattr(
        completeness,
        "_title_folders",
        lambda roots=None: [(downloads / "Frieren", "Default", None)],
    )

    body = client.get("/api/autosync/series").get_json()

    assert body["checked_at"] == "2026-12-17T10:00:00+00:00"
    assert [s["title"] for s in body["series"]] == [
        "DAN DA DAN",
        "Frieren: Beyond Journey's End",
    ]
    dandadan, frieren = body["series"]
    assert dandadan["autosync"] is False
    assert frieren["autosync"] is True
    assert frieren["missing"] == 3 and frieren["waiting"] == 1
    assert frieren["poster"] == "/api/library/poster?folder=Frieren"
    assert dandadan["poster"] is None
    assert frieren["last_sync"] is None


def test_the_last_run_is_joined_per_copy(client, autosync_on, monkeypatch):
    monkeypatch.setattr(completeness, "state", lambda: _report(FRIEREN))
    monkeypatch.setattr(completeness, "_title_folders", lambda roots=None: [])
    db.set_autosync_state(
        last_run="2026-12-17T03:00:00+00:00",
        last_report=json.dumps(
            {
                "started_at": "2026-12-17T03:00:00+00:00",
                "finished_at": "2026-12-17T03:01:00+00:00",
                "results": [
                    {
                        "series_url": FRIEREN["series_url"],
                        "where": "Default",
                        "status": "queued",
                        "episodes": 2,
                        "language": "German Dub",
                    },
                    {
                        "series_url": FRIEREN["series_url"],
                        "where": "Other",
                        "status": "skipped",
                        "reason": "x",
                    },
                ],
            }
        ),
    )

    body = client.get("/api/autosync/series").get_json()

    assert body["last_run"] == "2026-12-17T03:01:00+00:00"
    assert body["series"][0]["last_sync"] == {
        "status": "queued",
        "episodes": 2,
        "language": "German Dub",
        "reason": None,
    }


def test_no_check_yet_means_an_empty_list(client, autosync_on, monkeypatch):
    monkeypatch.setattr(
        completeness, "state", lambda: {"running": True, "report": None}
    )
    body = client.get("/api/autosync/series").get_json()
    assert body["series"] == [] and body["check_running"] is True


class _Session:
    done = False


def test_the_captcha_status_says_since_when_it_is_open(client, monkeypatch):
    from aniworld_plus.playwright import captcha

    item = db.add_to_queue(
        title="A",
        series_url="https://aniworld.to/anime/stream/a",
        episodes=["https://aniworld.to/anime/stream/a/staffel-1/episode-1"],
        language="German Dub",
        provider="VOE",
    )
    monkeypatch.setitem(captcha._active_sessions, item, _Session())
    monkeypatch.setattr(
        captcha,
        "_captcha_holder",
        {"url": "u", "since": 1700000000.5, "queue_id": item},
    )

    body = client.get(f"/api/captcha/{item}/status").get_json()
    assert body == {"active": True, "done": False, "since": 1700000000.5}

    # another item holds the browser: no clock for this one
    monkeypatch.setattr(
        captcha, "_captcha_holder", {"url": "u", "since": 1.0, "queue_id": item + 1}
    )
    assert "since" not in client.get(f"/api/captcha/{item}/status").get_json()
