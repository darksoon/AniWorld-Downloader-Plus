"""Telegram push when a download waits on a captcha."""

from aniworld.web import captcha_push, db


def _env(tmp_path, monkeypatch):
    f = tmp_path / "tg.env"
    f.write_text("BOT_TOKEN=abc\nCHAT_ID=42\n")
    monkeypatch.setenv("ANIWORLD_TELEGRAM_ENV_FILE", str(f))


def test_message_names_title_and_link(client, monkeypatch):
    qid = db.add_to_queue(
        "Alvin", "https://s.to/serie/alvin", ["e1"], "German Dub", "VOE"
    )
    monkeypatch.setenv("ANIWORLD_CAPTCHA_TIMEOUT", "600")
    text = captcha_push.message(qid)
    assert "Alvin" in text and "10 Min" in text and "/queue" in text


def test_push_once_per_item_and_sets_url(client, tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    sent = []
    monkeypatch.setattr(captcha_push, "_send", sent.append)
    monkeypatch.setattr(captcha_push, "_last_push", {})

    class Now:
        def __init__(self, target, args, daemon):
            self.f, self.a = target, args

        def start(self):
            self.f(*self.a)

    monkeypatch.setattr(captcha_push.threading, "Thread", Now)
    qid = db.add_to_queue(
        "Alvin", "https://s.to/serie/alvin", ["e1"], "German Dub", "VOE"
    )
    captcha_push.on_captcha_start(qid, "https://s.to/x")
    captcha_push.on_captcha_start(qid, "https://s.to/x")
    assert len(sent) == 1
    assert db.get_queue_item(qid)["captcha_url"] == "https://s.to/x"


def test_missing_config_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIWORLD_TELEGRAM_ENV_FILE", str(tmp_path / "missing"))
    assert captcha_push._config() is None
    captcha_push._send("x")  # must not raise
