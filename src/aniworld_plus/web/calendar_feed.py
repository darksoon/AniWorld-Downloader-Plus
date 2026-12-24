"""The release calendar as an address other calendars can subscribe to (iCal).

Calendar apps cannot sign in, so the address itself is the secret: it holds a
random token, shows nothing but the dates of the own series, and can be
replaced or switched off at any time.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import db, release_calendar

# "German" and "English" stand for dub and subtitles, like the page's filter
FILTERS = ("", "German Dub", "German Sub", "German", "English")
LENGTH = timedelta(minutes=25)
LINE = 75  # bytes a line may have, RFC 5545

_SCHEMA = """
CREATE TABLE IF NOT EXISTS homelab_calendar_feed (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    token TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)
"""

_NAMES = {
    "de": {
        "German Dub": "deutsche Synchro",
        "German Sub": "deutsche Untertitel",
        "English Dub": "englische Synchro",
        "English Sub": "englische Untertitel",
        "calendar": "Meine Serien",
    },
    "en": {
        "German Dub": "German dub",
        "German Sub": "German subtitles",
        "English Dub": "English dub",
        "English Sub": "English subtitles",
        "calendar": "My series",
    },
}


def token():
    """The token in use, None while there is no address."""
    with db.session() as conn:
        conn.execute(_SCHEMA)
        row = conn.execute("SELECT token FROM homelab_calendar_feed").fetchone()
    return row["token"] if row else None


def renew():
    """Make a new address; one that was handed out before stops working."""
    fresh = secrets.token_urlsafe(32)
    with db.session() as conn:
        conn.execute(_SCHEMA)
        conn.execute(
            "INSERT OR REPLACE INTO homelab_calendar_feed (id, token) VALUES (1, ?)",
            (fresh,),
        )
    return fresh


def switch_off():
    with db.session() as conn:
        conn.execute(_SCHEMA)
        conn.execute("DELETE FROM homelab_calendar_feed")


def valid(given):
    held = token()
    return bool(held) and hmac.compare_digest(held.encode(), given.encode())


# ---------------------------------------------------------------------------
# Writing the calendar
# ---------------------------------------------------------------------------
def _text(value):
    value = "".join(c if c.isprintable() or c == "\n" else " " for c in str(value))
    for char in "\\;,":
        value = value.replace(char, "\\" + char)
    return value.replace("\n", "\\n")


def _fold(line):
    """Break a long line; what continues it starts with a space."""
    parts, part = [], b""
    for char in line:
        raw = char.encode()
        if len(part) + len(raw) > LINE:
            parts.append(part)
            part = b" "
        part += raw
    return b"\r\n".join([*parts, part])


def _when(day, clock):
    """DTSTART and DTEND; an all-day entry when only the day is known."""
    if clock:
        try:
            berlin = ZoneInfo("Europe/Berlin")
        except ZoneInfoNotFoundError:  # no timezone data on this system
            berlin = None
        if berlin:
            start = datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=berlin)
            start = start.astimezone(UTC)
            return (
                f"DTSTART:{start:%Y%m%dT%H%M%SZ}",
                f"DTEND:{start + LENGTH:%Y%m%dT%H%M%SZ}",
            )
    first = date.fromisoformat(day)
    return (
        f"DTSTART;VALUE=DATE:{first:%Y%m%d}",
        f"DTEND;VALUE=DATE:{first + timedelta(days=1):%Y%m%d}",
    )


def _event(item, tracks, names, stamp):
    number = f"S{item['season']:02d}E{item['episode']:02d}"
    # An episode comes out once per language: the date may move, the id stays
    identity = f"{item['url']}|{tracks[0]['language']}"
    times = [track["time"] for track in tracks if track["time"]]
    return [
        "BEGIN:VEVENT",
        f"UID:{hashlib.sha256(identity.encode()).hexdigest()[:32]}@aniworld-plus",
        f"DTSTAMP:{stamp}",
        *_when(item["date"], min(times, default=None)),
        f"SUMMARY:{_text(item['title'])} {number}",
        "DESCRIPTION:" + _text(", ".join(names[t["language"]] for t in tracks)),
        f"URL:{item['url']}",
        "TRANSP:TRANSPARENT",  # does not make the day look busy
        "END:VEVENT",
    ]


def build(language="", ui_language="en"):
    """The calendar of the own series as bytes."""
    names = _NAMES.get(ui_language, _NAMES["en"])
    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AniWorld Downloader Plus//Calendar//EN",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{names['calendar']}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT3H",
        "X-PUBLISHED-TTL:PT3H",
    ]
    for item in release_calendar.overview()["items"]:
        if not (item["mine"] or item["watched"]):
            continue
        tracks = [t for t in item["tracks"] if t["language"].startswith(language)]
        if tracks:
            lines += _event(item, tracks, names, stamp)
    lines.append("END:VCALENDAR")
    return b"\r\n".join(_fold(line) for line in lines) + b"\r\n"
