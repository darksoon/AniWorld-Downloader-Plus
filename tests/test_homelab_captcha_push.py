"""Telegram push when a download waits on a captcha."""

import pytest

from aniworld_plus.web import captcha_push, db, telegram


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(captcha_push, "_last_push", {})
    monkeypatch.setattr(captcha_push, "_pending", {})
    monkeypatch.setattr(captcha_push, "_watched", None)
    monkeypatch.setattr(captcha_push, "_missed", None)


@pytest.fixture
def push(client, monkeypatch):
    """Let a captcha of a new queue item wait until its push is due."""
    sent = []
    monkeypatch.setattr(telegram, "push", lambda *args: sent.append(args))

    def wait():
        number = len(db.get_queue())
        qid = db.add_to_queue(
            f"Show {number}",
            f"https://s.to/serie/{number}",
            ["e1"],
            "German Dub",
            "VOE",
        )
        captcha_push.notify(qid)
        captcha_push._fire(qid)
        return len(sent)

    return wait


def test_a_missed_captcha_silences_the_next_ones(push):
    assert push() == 1
    captcha_push.missed()
    assert push() == 1
    captcha_push.missed()
    assert push() == 1
    captcha_push.answered()
    assert push() == 2


def test_the_silence_ends_by_itself(push, monkeypatch):
    captcha_push.missed()
    assert push() == 0
    # a later miss does not start the six hours anew
    monkeypatch.setattr(captcha_push, "_missed", captcha_push._missed - 6 * 3600 + 60)
    captcha_push.missed()
    assert push() == 0
    monkeypatch.setattr(captcha_push, "_missed", captcha_push._missed - 61)
    assert push() == 1


def test_no_push_while_the_queue_page_is_open(push, client, monkeypatch):
    client.get("/api/queue?status=running&limit=5")  # a script or another page
    assert push() == 1
    client.get("/api/queue?limit=5&view=1")
    assert push() == 1
    monkeypatch.setattr(captcha_push, "_watched", captcha_push._watched - 31)
    assert push() == 2


def test_solving_a_parked_captcha_brings_the_messages_back(push, client):
    qid = db.add_to_queue("Alvin", "https://s.to/a", ["e1"], "German Dub", "VOE")
    item = db.get_queue_item(qid)
    db.park_episodes(item, ["e1"], whole_item=True)
    captcha_push.missed()
    assert client.post(f"/api/queue/{qid}/unpark").status_code == 200
    assert push() == 1


def test_message_names_title_and_link(client):
    qid = db.add_to_queue(
        "Alvin", "https://s.to/serie/alvin", ["e1"], "German Dub", "VOE"
    )
    for text in captcha_push.message(qid):
        assert "Alvin" in text and "/queue" in text


def test_push_waits_and_is_cancelled_when_solved(client, monkeypatch):
    sent = []
    monkeypatch.setattr(telegram, "send", sent.append)
    monkeypatch.setattr(captcha_push, "_last_push", {})
    monkeypatch.setattr(captcha_push, "_pending", {})
    qid = db.add_to_queue(
        "Alvin", "https://s.to/serie/alvin", ["e1"], "German Dub", "VOE"
    )
    captcha_push.on_captcha_start(qid, "https://s.to/x")
    assert db.get_queue_item(qid)["captcha_url"] == "https://s.to/x"
    captcha_push.on_captcha_end(qid)  # solved itself within the delay
    captcha_push._fire(qid)  # a timer that raced the cancel does nothing
    assert sent == []
    assert db.get_queue_item(qid)["captcha_url"] is None


def test_push_once_per_item(client, monkeypatch):
    sent = []
    monkeypatch.setattr(telegram, "send", sent.append)
    monkeypatch.setattr(captcha_push, "_last_push", {})
    monkeypatch.setattr(captcha_push, "_pending", {})
    qid = db.add_to_queue(
        "Alvin", "https://s.to/serie/alvin", ["e1"], "German Dub", "VOE"
    )
    for _ in range(2):
        captcha_push.notify(qid)
        captcha_push._fire(qid)
    assert len(sent) == 1
    captcha_push.cancel(qid)


def test_missing_config_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIWORLD_TELEGRAM_ENV_FILE", str(tmp_path / "missing"))
    assert telegram.config() is None
    telegram.send("x")  # must not raise
