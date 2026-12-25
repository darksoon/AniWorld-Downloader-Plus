"""Telegram messages: what is sent, where to, and in which language.

Set up on the settings page (bot token and chat id in the .env). A file with
BOT_TOKEN= and CHAT_ID= lines named by ANIWORLD_TELEGRAM_ENV_FILE works as well
and is used when the settings hold no complete pair.
"""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from ..logger import get_logger

logger = get_logger(__name__)

API = "https://api.telegram.org"
DEFAULT_URL = "http://localhost:8080"
# What a message can be about, each can be switched off on its own
EVENTS = ("captcha", "better", "dub", "requests", "done")
# "done" is off until somebody asks for it: it comes after every download run
DEFAULT_EVENTS = "captcha,better,dub,requests"

_TOKEN = re.compile(r"\d{5,20}:[A-Za-z0-9_-]{30,80}", re.ASCII)
_CHAT = re.compile(r"-?\d{1,20}|@[A-Za-z]\w{3,40}", re.ASCII)


def valid_token(text):
    return bool(_TOKEN.fullmatch(text))


def valid_chat(text):
    return bool(_CHAT.fullmatch(text))


def _env(name):
    return os.environ.get(name, "").strip()


def _from_file():
    path = _env("ANIWORLD_TELEGRAM_ENV_FILE")
    if not path:
        return None
    values = {}
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    values[key.strip()] = value.strip().strip("\"'")
    except (OSError, UnicodeDecodeError):
        return None
    if not values.get("BOT_TOKEN") or not values.get("CHAT_ID"):
        return None
    return {"token": values["BOT_TOKEN"], "chat": values["CHAT_ID"], "source": "file"}


def config():
    """{"token", "chat", "source"}, or None while Telegram is not set up."""
    token = _env("ANIWORLD_TELEGRAM_BOT_TOKEN")
    chat = _env("ANIWORLD_TELEGRAM_CHAT_ID")
    if token and chat:
        return {"token": token, "chat": chat, "source": "settings"}
    return _from_file()


def events():
    raw = os.environ.get("ANIWORLD_TELEGRAM_EVENTS", DEFAULT_EVENTS)
    wanted = {part.strip().lower() for part in raw.split(",")}
    return [event for event in EVENTS if event in wanted]


def base_url():
    return (_env("ANIWORLD_PUBLIC_URL") or DEFAULT_URL).rstrip("/")


class TelegramError(Exception):
    """`code` says what went wrong, the page has a text for each."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _call(token, method, params, timeout=20):
    """One Bot API call. The token is part of the URL, so no error text leaves."""
    if not valid_token(token):
        raise TelegramError("token")
    data = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(
            f"{API}/bot{token}/{method}", data=data, timeout=timeout
        ) as response:
            return json.load(response).get("result")
    except urllib.error.HTTPError as exc:
        codes = {400: "chat", 401: "token", 403: "chat", 404: "token", 409: "busy"}
        raise TelegramError(codes.get(exc.code, "failed")) from None
    except (OSError, ValueError, AttributeError):
        raise TelegramError("network") from None


def quiet_hours():
    """ "23:00-07:00", or "" when every message may ring."""
    from .queue_pause import valid_window

    window = _env("ANIWORLD_TELEGRAM_QUIET")
    return window if valid_window(window) else ""


def _quiet(now=None):
    from .queue_pause import _window_state

    window = quiet_hours()
    return bool(window) and _window_state(window, now or datetime.now())[0]


def send(text):
    """Send to the configured chat, without a sound at night. Never raises."""
    cfg = config()
    if not cfg:
        return
    message = {"chat_id": cfg["chat"], "text": text}
    if _quiet():
        message["disable_notification"] = "true"
    try:
        _call(cfg["token"], "sendMessage", message)
    except TelegramError as exc:
        logger.warning("Telegram message could not be sent (%s)", exc.code)


def push(event, german, english):
    """Send one message in the language of the web UI, if its kind is on."""
    from .settings_store import ui_language

    if event in events():
        send(german if ui_language() == "de" else english)


def test():
    """Send a test message. {"ok": True} or {"ok": False, "error": code}."""
    from .settings_store import ui_language

    cfg = config()
    if not cfg:
        return {"ok": False, "error": "not_set"}
    text = (
        "✅ AniWorld-Downloader Plus: Telegram ist eingerichtet."
        if ui_language() == "de"
        else "✅ AniWorld-Downloader Plus: Telegram is set up."
    )
    try:
        _call(
            cfg["token"],
            "sendMessage",
            {"chat_id": cfg["chat"], "text": f"{text}\n{base_url()}"},
            timeout=10,
        )
    except TelegramError as exc:
        return {"ok": False, "error": exc.code}
    return {"ok": True}


def find_chats(token=None):
    """The chats that wrote to the bot lately, newest first."""
    token = token or _env("ANIWORLD_TELEGRAM_BOT_TOKEN")
    if not token:
        return {"ok": False, "error": "no_token"}
    try:
        updates = _call(token, "getUpdates", {"timeout": 0}, timeout=10)
    except TelegramError as exc:
        return {"ok": False, "error": exc.code}
    chats = {}
    for update in reversed(updates if isinstance(updates, list) else []):
        for part in update.values() if isinstance(update, dict) else ():
            chat = part.get("chat") if isinstance(part, dict) else None
            if not isinstance(chat, dict) or not valid_chat(str(chat.get("id"))):
                continue
            person = f"{chat.get('first_name') or ''} {chat.get('last_name') or ''}"
            name = chat.get("title") or person.strip() or chat.get("username") or ""
            chats.setdefault(str(chat["id"]), str(name)[:80])
    return {
        "ok": True,
        "chats": [{"id": chat, "name": name} for chat, name in chats.items()][:10],
    }
