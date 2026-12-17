"""Telegram push when a download waits on a captcha.

The captcha only waits a few minutes for someone to solve it in the queue
viewer. Without a push nobody notices and the download fails. The bot token
and chat id come from the same env file the error notifier uses.
"""

import logging
import os
import threading
import time
import urllib.parse
import urllib.request

from . import db

logger = logging.getLogger(__name__)

DEFAULT_ENV_FILE = ""  # off until ANIWORLD_TELEGRAM_ENV_FILE names a file
# One push per queue item in this window, a season can hit several captchas
REPEAT_SECONDS = 90
_last_push = {}
_last_lock = threading.Lock()


def _config():
    path = os.getenv("ANIWORLD_TELEGRAM_ENV_FILE", DEFAULT_ENV_FILE)
    if not path:
        return None
    cfg = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    cfg[key.strip()] = value.strip().strip('"')
    except OSError:
        return None
    if not cfg.get("BOT_TOKEN") or not cfg.get("CHAT_ID"):
        return None
    return cfg


def message(queue_id):
    item = db.get_queue_item(queue_id) or {}
    title = item.get("title") or f"Auftrag {queue_id}"
    base = os.getenv("ANIWORLD_PUBLIC_URL", "http://localhost:8080").rstrip("/")
    return (
        f"🧩 Captcha bei {title}\n"
        "Der Download wartet darauf, nur wenige Minuten.\n"
        f"Direkt lösen: {base}/queue#captcha={queue_id}"
    )


def _send(text):
    cfg = _config()
    if not cfg:
        return
    data = urllib.parse.urlencode({"chat_id": cfg["CHAT_ID"], "text": text}).encode()
    url = f"https://api.telegram.org/bot{cfg['BOT_TOKEN']}/sendMessage"
    try:
        with urllib.request.urlopen(url, data=data, timeout=20):
            pass
    except Exception as exc:  # a failed push must never break the download
        logger.warning("Captcha push failed: %s", exc)


# Most player checks solve themselves within seconds, only push when one is
# still open after this delay
DELAY_SECONDS = 25
_pending = {}


def _fire(queue_id, timer=None):
    with _last_lock:
        current = _pending.get(queue_id)
        if current is None or (timer is not None and current is not timer):
            return
        del _pending[queue_id]
        now = time.monotonic()
        last = _last_push.get(queue_id)
        if last is not None and now - last < REPEAT_SECONDS:
            return
        _last_push[queue_id] = now
    try:
        text = message(queue_id)
    except Exception:
        logger.exception("Captcha push text failed")
        return
    _send(text)


def notify(queue_id):
    """Push after DELAY_SECONDS unless the captcha ended first. Never raises."""
    timer = threading.Timer(DELAY_SECONDS, lambda: _fire(queue_id, timer))
    timer.daemon = True
    with _last_lock:
        old = _pending.pop(queue_id, None)
        if old is not None:
            old.cancel()
        _pending[queue_id] = timer
    timer.start()


def cancel(queue_id):
    with _last_lock:
        timer = _pending.pop(queue_id, None)
    if timer is not None:
        timer.cancel()


def on_captcha_start(queue_id, url):
    db.set_captcha_url(queue_id, url)
    notify(queue_id)


def on_captcha_end(queue_id):
    cancel(queue_id)
    db.clear_captcha_url(queue_id)
