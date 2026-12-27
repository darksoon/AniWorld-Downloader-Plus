"""Telegram push when a download waits on a captcha.

The captcha only waits a few minutes for someone to solve it in the queue
viewer. Without a push nobody notices and the download fails.
"""

import logging
import threading
import time

from . import db, telegram

logger = logging.getLogger(__name__)

# One push per queue item in this window, a season can hit several captchas
REPEAT_SECONDS = 90
_last_push = {}
# Whoever has the queue page open sees the captcha there. The page asks every
# few seconds while it is visible, so this long after the last time it is closed.
WATCH_SECONDS = 30
# Nobody reacted: stay silent this long, or until somebody solves one again
QUIET_SECONDS = 6 * 3600
_watched = None  # when the queue page last asked
_missed = None  # when a captcha last ran out
_last_lock = threading.Lock()


def watching():
    """The queue page is open somewhere, no push needed."""
    global _watched
    with _last_lock:
        _watched = time.monotonic()


def answered():
    """Somebody takes care of captchas (again)."""
    global _missed
    with _last_lock:
        _missed = None


def missed():
    """A captcha ran out. The next ones wait in the queue without a push."""
    global _missed
    with _last_lock:
        if _missed is None or time.monotonic() - _missed >= QUIET_SECONDS:
            _missed = time.monotonic()


def message(queue_id):
    """The text in German and in English."""
    item = db.get_queue_item(queue_id) or {}
    title = item.get("title")
    link = f"{telegram.base_url()}/queue#captcha={queue_id}"
    return (
        (
            f"🧩 Captcha bei {title or f'Auftrag {queue_id}'}\n"
            "Der Download wartet darauf, nur wenige Minuten.\n"
            f"Direkt lösen: {link}"
        ),
        (
            f"🧩 Captcha for {title or f'job {queue_id}'}\n"
            "The download waits for it, only a few minutes.\n"
            f"Solve it: {link}"
        ),
    )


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
        if _watched is not None and now - _watched < WATCH_SECONDS:
            return
        if _missed is not None and now - _missed < QUIET_SECONDS:
            return
        _last_push[queue_id] = now
    try:
        texts = message(queue_id)
    except Exception:
        logger.exception("Captcha push text failed")
        return
    telegram.push("captcha", *texts)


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
