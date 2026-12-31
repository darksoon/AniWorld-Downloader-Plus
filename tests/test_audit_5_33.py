"""Small faults the audit for 5.33.0 found."""

import threading
import time
from types import SimpleNamespace

import pytest

from aniworld_plus.models.common import http
from aniworld_plus.web import (
    auth,
    completeness,
    db,
    discord_bot,
    history,
    library,
    schedule,
    watchlist,
)
from aniworld_plus.web import requests as download_requests
from aniworld_plus.web.media import episode_keys
from aniworld_plus.web.views import api_notifications

URL = "https://aniworld.to/anime/stream/x"
EP = f"{URL}/staffel-1/episode-1"


@pytest.mark.parametrize(
    ("name", "keys"),
    [
        ("Show S1E5.mkv", [(1, 5)]),
        ("Show.s1e12.mkv", [(1, 12)]),
        ("Show S01E1.mkv", [(1, 1)]),
        ("ShowS01E01.mkv", [(1, 1)]),
        ("Show S01E01-E02.mkv", [(1, 1), (1, 2)]),
        ("PS5E1 Trailer.mkv", []),
        ("Show [A1S1E2F3].mkv", []),
    ],
)
def test_one_digit_numbers(name, keys):
    assert episode_keys(name) == keys


@pytest.mark.parametrize(
    ("text", "cron"),
    [
        ("alle 6 Stunden", "0 */6 * * *"),
        ("jede 1 stunde", "0 */1 * * *"),
        ("alle 30 Minuten", "*/30 * * * *"),
        ("every 6 hours", "0 */6 * * *"),
    ],
)
def test_german_steps(text, cron):
    assert str(schedule.parse(text)) == str(schedule.parse(cron))


def test_german_days_get_the_hint_about_fixed_times():
    with pytest.raises(schedule.ScheduleError, match="interval"):
        schedule.parse("alle 3 Tage")


def test_a_cut_off_key_is_replaced(tmp_path, monkeypatch):
    path = tmp_path / ".flask_secret"
    monkeypatch.setattr(auth, "_SECRET_KEY_PATH", path)
    path.write_bytes(b"")
    key = auth.get_or_create_secret_key()
    assert len(key) == 32 and path.read_bytes() == key
    assert auth.get_or_create_secret_key() == key


def test_deleting_waits_for_a_running_repair(tmp_path, monkeypatch, client):
    (tmp_path / "Show").mkdir()
    monkeypatch.setattr(library, "_resolve_base", lambda *_: tmp_path)
    with completeness._delete_lock:
        worker = threading.Thread(target=lambda: library.delete("Show"), daemon=True)
        worker.start()
        time.sleep(0.2)
        assert (tmp_path / "Show").is_dir()
    worker.join(5)
    assert not (tmp_path / "Show").exists()


@pytest.mark.parametrize("value", ["abc", [1], True, -1])
def test_a_season_that_is_no_number(value, client):
    with pytest.raises(library.LibraryError):
        library.delete("Show", season=value)


def test_discord_does_not_queue_twice(client, monkeypatch):
    series = SimpleNamespace(
        seasons=[SimpleNamespace(episodes=[SimpleNamespace(url=EP)])]
    )
    monkeypatch.setattr(
        discord_bot,
        "resolve_provider",
        lambda url: SimpleNamespace(series_cls=lambda url: series),
    )
    for _ in range(2):
        discord_bot._enqueue("X", URL, "series", "German Dub", "VOE", "a", "1")
    assert len(db.get_queue()) == 1


def test_meanwhile_leaves_failing_episodes_alone_for_a_while(client, monkeypatch):
    monkeypatch.setattr(
        watchlist, "available_episodes", lambda url, language: ("X", None, [EP])
    )
    monkeypatch.setattr(history, "failure_pauses", lambda urls, now=None: {EP: "x"})
    entry = {"series_url": URL, "language": "German Dub", "custom_path_id": None}
    assert watchlist._queue_meanwhile(entry, "X", []) == 0
    assert watchlist._queue_meanwhile(entry, "X", [], by_hand=True) == 1


def test_a_skipped_gap_comes_up_again_the_next_day(client):
    db.mark_backfill_attempt(URL, "/x", days_ago=6)
    assert db.backfill_attempted_recently(URL, "/x", 7)
    assert not db.backfill_attempted_recently(URL, "/x", 6)


def test_a_login_that_worked_today_is_not_reported(client, monkeypatch):
    monkeypatch.setattr(http, "_saved_login_fallbacks", {})
    monkeypatch.setattr(http, "_saved_login_ok", {})
    http._record_saved_login_fallback("serienstream.to")
    assert api_notifications._login_events()
    http._saved_login_ok["serienstream.to"] = time.time()
    assert not api_notifications._login_events()


@pytest.mark.parametrize("address", ["64:ff9b::7f00:1", "2002:7f00:1::1", "127.0.0.1"])
def test_internal_addresses_in_disguise(monkeypatch, address):
    resolver = SimpleNamespace(
        getaddrinfo=lambda *_: [(0, 0, 0, "", (address, 0))],
    )
    monkeypatch.setattr(http, "GLOBAL_SESSION", SimpleNamespace(resolver=resolver))
    assert http.public_addresses("x.example") == []


def test_only_what_an_admin_decided_reaches_the_bell(client):
    with db.session() as conn:
        download_requests._ensure(conn)
        for title, status, by in (
            ("A", download_requests.DECLINED, "boss"),
            ("B", download_requests.APPROVED, download_requests.BY_ITSELF),
            ("C", download_requests.PENDING, None),
        ):
            conn.execute(
                "INSERT INTO homelab_requests (user_id, title, payload, status,"
                " decided_at, decided_by) VALUES (7, ?, '{}', ?, datetime('now'), ?)",
                (title, status, by),
            )
    assert [r["title"] for r in download_requests.decided_for(7, 7)] == ["A"]
    assert download_requests.decided_for(8, 7) == []
