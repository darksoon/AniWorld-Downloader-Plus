"""Telegram push when a download waits on a captcha."""

from aniworld_plus.web import captcha_push, db, telegram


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
