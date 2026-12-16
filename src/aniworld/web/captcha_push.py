"""Homelab: Telegram push when a download waits on a captcha.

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

DEFAULT_ENV_FILE = "/etc/aniworld-fehler.env"
# One push per queue item in this window, a season can hit several captchas
REPEAT_SECONDS = 600
_last_push = {}
_last_lock = threading.Lock()


def _config():
    path = os.getenv("ANIWORLD_TELEGRAM_ENV_FILE", DEFAULT_ENV_FILE)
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
    base = os.getenv("ANIWORLD_PUBLIC_URL", "http://aniworld.lan").rstrip("/")
    try:
        minutes = max(1, int(os.getenv("ANIWORLD_CAPTCHA_TIMEOUT", "") or 120) // 60)
    except ValueError:
        minutes = 2
    return (
        f"🧩 Captcha bei {title}\n"
        f"Der Download wartet etwa {minutes} Min. darauf.\n"
        f"Lösen: {base}/queue → „Captcha lösen“"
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


def notify(queue_id):
    """Send the push in the background, never raises."""
    now = time.monotonic()
    with _last_lock:
        last = _last_push.get(queue_id)
        if last is not None and now - last < REPEAT_SECONDS:
            return
        _last_push[queue_id] = now
    try:
        text = message(queue_id)
    except Exception:
        logger.exception("Captcha push text failed")
        return
    threading.Thread(target=_send, args=(text,), daemon=True).start()


def on_captcha_start(queue_id, url):
    db.set_captcha_url(queue_id, url)
    notify(queue_id)
