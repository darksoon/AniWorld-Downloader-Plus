"""Telegram: the settings card, who gets what, and what never leaves the server."""

import io
import json
import re
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from dotenv import dotenv_values

from aniworld_plus.web import settings_store, telegram, worker
from aniworld_plus.web.views import ADMIN_ENDPOINTS

TOKEN = "123456789:" + "Ab_-" * 9
WEB = Path(settings_store.__file__).parent


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for key in ("BOT_TOKEN", "CHAT_ID", "EVENTS", "ENV_FILE", "QUIET"):
        monkeypatch.delenv(f"ANIWORLD_TELEGRAM_{key}", raising=False)
    monkeypatch.setenv("ANIWORLD_PUBLIC_URL", "http://plus.test")


@pytest.fixture
def env_file(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_store, "ANIWORLD_CONFIG_DIR", tmp_path)
    return tmp_path / ".env"


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setenv("ANIWORLD_TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("ANIWORLD_TELEGRAM_CHAT_ID", "42")


@pytest.fixture
def api(monkeypatch):
    """The Bot API: `calls` collects (method, form), `answer` is what it says."""

    state = SimpleNamespace(calls=[], answer={"ok": True, "result": {}})

    def urlopen(url, data=None, timeout=None):
        state.calls.append((url.rsplit("/", 1)[1], data.decode()))
        if isinstance(state.answer, int):
            raise urllib.error.HTTPError(url, state.answer, "no", {}, io.BytesIO())
        if isinstance(state.answer, Exception):
            raise state.answer
        return io.BytesIO(json.dumps(state.answer).encode())

    monkeypatch.setattr(telegram.urllib.request, "urlopen", urlopen)
    return state


def save(client, **fields):
    return client.put("/api/settings", json={"telegram": fields})


def test_saving_applies_at_once_and_survives_a_restart(client, env_file):
    response = save(
        client,
        token=TOKEN,
        chat_id="-100123",
        events=["done", "better"],
        public_url="http://nas:8080/",
    )
    assert response.status_code == 200
    assert telegram.config() == {
        "token": TOKEN,
        "chat": "-100123",
        "source": "settings",
    }
    stored = dotenv_values(env_file)
    assert stored["ANIWORLD_TELEGRAM_BOT_TOKEN"] == TOKEN
    assert stored["ANIWORLD_TELEGRAM_CHAT_ID"] == "-100123"
    assert stored["ANIWORLD_TELEGRAM_EVENTS"] == "better,done"
    assert stored["ANIWORLD_PUBLIC_URL"] == "http://nas:8080"


def test_the_token_never_leaves_the_server(client, env_file, ready):
    page = client.get("/api/settings")
    assert TOKEN not in page.get_data(as_text=True)
    assert page.get_json()["telegram"]["token_set"] is True
    export = client.get("/api/settings/env").get_data(as_text=True)
    assert TOKEN not in export
    assert "ANIWORLD_TELEGRAM_CHAT_ID=42" in export
    # the mask comes back unchanged and keeps it, an empty field removes it
    save(client, token=settings_store.SECRET_PLACEHOLDER)
    assert telegram.config()["token"] == TOKEN
    save(client, token="")
    assert telegram.config() is None


@pytest.mark.parametrize(
    "fields",
    [
        {"token": "abc"},
        {"token": f"{TOKEN}/../x"},
        {"token": f"{TOKEN}\nX=1"},
        {"chat_id": "my phone"},
        {"chat_id": "1\n2"},
        {"events": ["everything"]},
        {"events": "captcha"},
        {"events": [["captcha"]]},
        {"quiet": "23:00-"},
        {"quiet": "23:00-23:00"},
        {"quiet": "25:00-07:00"},
        {"public_url": "javascript:alert(1)"},
        {"public_url": "http://user:pw@nas"},
        {"public_url": "http://nas:port"},
    ],
)
def test_nonsense_is_refused(client, env_file, fields):
    assert save(client, **fields).status_code == 400
    assert not env_file.exists()


def test_a_file_still_works_and_the_settings_win(client, tmp_path, monkeypatch):
    path = tmp_path / "telegram.env"
    path.write_text(f'BOT_TOKEN="{TOKEN}"\nCHAT_ID=7\n', encoding="utf-8")
    monkeypatch.setenv("ANIWORLD_TELEGRAM_ENV_FILE", str(path))
    assert telegram.config()["source"] == "file"
    data = client.get("/api/settings").get_json()["telegram"]
    assert data["source"] == "file" and data["token_set"] is False
    monkeypatch.setenv("ANIWORLD_TELEGRAM_CHAT_ID", "42")
    assert telegram.config()["chat"] == "7"  # half a pair is none
    monkeypatch.setenv("ANIWORLD_TELEGRAM_BOT_TOKEN", TOKEN)
    assert telegram.config()["chat"] == "42"


def test_only_wanted_messages_in_the_language_of_the_page(monkeypatch, ready):
    sent = []
    monkeypatch.setattr(telegram, "send", sent.append)
    monkeypatch.setenv("ANIWORLD_UI_LANGUAGE", "de")
    telegram.push("better", "deutsch", "english")
    telegram.push("done", "deutsch", "english")  # off by default
    monkeypatch.setenv("ANIWORLD_UI_LANGUAGE", "en")
    telegram.push("better", "deutsch", "english")
    assert sent == ["deutsch", "english"]
    monkeypatch.setenv("ANIWORLD_TELEGRAM_EVENTS", "")
    telegram.push("better", "deutsch", "english")
    assert len(sent) == 2


def test_an_empty_queue_is_reported_when_asked_for(client, monkeypatch, ready):
    sent = []
    monkeypatch.setattr(telegram, "send", sent.append)
    monkeypatch.setenv("ANIWORLD_TELEGRAM_EVENTS", "done")
    assert worker._after_item("completed", 2) == 0
    assert "3" in sent[0] and "http://plus.test/history" in sent[0]


@pytest.mark.parametrize(
    "answer, code",
    [
        (401, "token"),
        (404, "token"),
        (403, "chat"),
        (400, "chat"),
        (409, "busy"),
        (500, "failed"),
        (TimeoutError("slow"), "network"),
    ],
)
def test_the_test_message_names_the_problem(client, ready, api, answer, code):
    api.answer = answer
    response = client.post("/api/telegram/test")
    assert response.get_json() == {"ok": False, "error": code}
    telegram.send("x")  # must not raise


def test_the_test_message_is_sent(client, ready, api):
    assert client.post("/api/telegram/test").get_json() == {"ok": True}
    method, form = api.calls[0]
    assert method == "sendMessage" and "chat_id=42" in form


def test_without_a_setup_nothing_is_called(client, api):
    assert client.post("/api/telegram/test").get_json()["error"] == "not_set"
    assert client.post("/api/telegram/chats").get_json()["error"] == "no_token"
    body = {"token": "../../x"}
    assert client.post("/api/telegram/chats", json=body).get_json()["error"] == "token"
    telegram.send("x")
    assert api.calls == []


def test_the_chats_that_wrote_to_the_bot(client, ready, api):
    api.answer = {
        "ok": True,
        "result": [
            {"update_id": 1, "message": {"chat": {"id": 5, "first_name": "Ada"}}},
            {"update_id": 2, "message": {"chat": {"id": 5, "first_name": "Ada"}}},
            {"update_id": 3, "my_chat_member": {"chat": {"id": -9, "title": "Home"}}},
            {"update_id": 4, "poll": {"id": 1}},
            {"update_id": 5, "message": {"chat": {"id": "<b>"}}},
        ],
    }
    body = {"token": settings_store.SECRET_PLACEHOLDER}
    result = client.post("/api/telegram/chats", json=body).get_json()
    assert result == {
        "ok": True,
        "chats": [{"id": "-9", "name": "Home"}, {"id": "5", "name": "Ada"}],
    }


def test_the_card_is_admin_only_and_fully_translated(client):
    assert {"api.send_test_telegram", "api.telegram_chats"} <= ADMIN_ENDPOINTS
    html = client.get("/settings").get_data(as_text=True)
    js = (WEB / "static" / "settings.js").read_text(encoding="utf-8")
    known = (WEB / "static" / "i18n.js").read_text(encoding="utf-8")
    for event in telegram.EVENTS:
        assert f'value="{event}"' in html
    keys = set(re.findall(r"settings\.telegram[\w.]*(?<!_)", html + js))
    keys -= {"settings.telegram.err"}
    codes = ("no_token", "not_set", "token", "chat", "busy", "network", "failed")
    keys |= {f"settings.telegram.err_{code}" for code in codes}
    assert not [key for key in keys if f'"{key}":' not in known]


def test_messages_make_no_sound_at_night(client, env_file, ready, api, monkeypatch):
    assert save(client, quiet="23:00-07:00").status_code == 200
    assert dotenv_values(env_file)["ANIWORLD_TELEGRAM_QUIET"] == "23:00-07:00"
    assert client.get("/api/settings").get_json()["telegram"]["quiet"] == "23:00-07:00"
    day = telegram.datetime(2026, 1, 1)
    for hour, quiet in ((22, False), (23, True), (3, True), (7, False)):
        assert telegram._quiet(day.replace(hour=hour)) is quiet
    monkeypatch.setattr(telegram, "_quiet", lambda: True)
    telegram.send("x")
    telegram.test()
    assert ["disable_notification" in form for _, form in api.calls] == [True, False]
    save(client, quiet="")
    assert telegram.quiet_hours() == ""
