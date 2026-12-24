"""The calendar address other apps subscribe to."""

import pytest

from aniworld_plus.web import calendar_feed, release_calendar


def item(**changes):
    return {
        "date": "2099-07-05",
        "time": "16:40",
        "title": "Frost",
        "season": 1,
        "episode": 3,
        "url": "https://aniworld.to/anime/stream/frost/staffel-1/episode-3",
        "mine": True,
        "watched": False,
        "tracks": [{"language": "German Dub", "time": "16:40", "released": False}],
        **changes,
    }


@pytest.fixture
def shown(monkeypatch):
    items = []
    monkeypatch.setattr(release_calendar, "overview", lambda **_: {"items": items})
    return items


def unfolded(raw):
    return raw.decode().replace("\r\n ", "").split("\r\n")


def test_times_are_german_and_days_without_a_time_are_whole_days(shown):
    shown += [
        item(),
        item(date="2099-01-05"),
        item(
            time=None,
            tracks=[{"language": "German Sub", "time": None, "released": False}],
        ),
    ]
    lines = unfolded(calendar_feed.build())
    assert "DTSTART:20990705T144000Z" in lines  # summer time
    assert "DTSTART:20990105T154000Z" in lines
    assert "DTSTART;VALUE=DATE:20990705" in lines
    assert "DTEND;VALUE=DATE:20990706" in lines


def test_only_own_series_in_the_chosen_language(shown):
    shown += [
        item(title="Fremd", mine=False),
        item(title="Merkliste", mine=False, watched=True),
        item(
            title="Englisch",
            tracks=[{"language": "English Sub", "time": None, "released": True}],
        ),
    ]
    assert calendar_feed.build("German").count(b"BEGIN:VEVENT") == 1
    assert b"Merkliste" in calendar_feed.build("German Dub")
    assert calendar_feed.build("").count(b"BEGIN:VEVENT") == 2


def test_titles_cannot_break_the_format(shown):
    shown.append(item(title="A, B; C\\D\r\nBEGIN:VEVENT " + "ü" * 90))
    raw = calendar_feed.build()
    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))
    lines = unfolded(raw)
    assert lines.count("BEGIN:VEVENT") == 1
    summary = next(line for line in lines if line.startswith("SUMMARY:"))
    assert summary.startswith("SUMMARY:A\\, B\\; C\\\\D ") and "ü" * 90 in summary


def test_a_moved_date_keeps_its_entry(shown):
    def uid():
        return [line for line in unfolded(calendar_feed.build()) if "UID" in line]

    shown.append(item())
    before = uid()
    shown[0]["date"] = "2099-07-12"
    assert uid() == before


def test_address_works_without_login_until_it_is_replaced(shown):
    from aniworld_plus.web.app import create_app

    client = create_app(auth_enabled=True).test_client()
    assert client.get("/calendar/None.ics").status_code == 404
    old = calendar_feed.renew()
    answer = client.get(f"/calendar/{old}.ics?language=German")
    assert answer.status_code == 200
    assert answer.content_type.startswith("text/calendar")
    assert client.get(f"/calendar/{old}.ics?language=x").status_code == 400
    new = calendar_feed.renew()
    assert client.get(f"/calendar/{old}.ics").status_code == 404
    assert client.get(f"/calendar/{new}.ics").status_code == 200
    calendar_feed.switch_off()
    assert client.get(f"/calendar/{new}.ics").status_code == 404
    for method in ("get", "post", "delete"):
        answer = getattr(client, method)("/api/calendar/feed")
        assert answer.status_code in (302, 401)
