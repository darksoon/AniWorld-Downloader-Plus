"""Titles the site lists as new although no episode is out yet."""

import time
from datetime import date, timedelta

import pytest

from aniworld_plus.models import AniworldSeason
from aniworld_plus.models.aniworld_to.markup import announced as announced_in
from aniworld_plus.web import announced, completeness

BASE = "https://aniworld.to/anime/stream"
DUB = (
    '<span class="lang-chip lang-chip--dub"><svg>'
    '<use href="#icon-flag-german"></use></svg></span>'
)


def row(number, day=None, chips="", css="upcoming"):
    note = f'<span class="badge">Sonntag, {day} ~23:59&nbsp;Uhr</span>' if day else ""
    return f"""<tr
        class="episode-row {css} "
        onclick="window.location='/anime/example/staffel-1/episode-{number}'">
        <td><span class="badge badge-upcoming">DEMNÄCHST</span>{note}</td>
        <td>{chips}</td></tr>"""


def test_the_first_day_of_a_title_without_episodes():
    assert announced_in(row(1, "17.01.2027") + row(2, "10.01.2027")) == "2027-01-10"
    assert announced_in(row(1)) == ""
    assert announced_in(row(1, "40.13.2027")) == ""


def test_a_title_with_an_episode_is_out():
    assert announced_in(row(1, css="") + row(2, "10.01.2027")) is None
    assert announced_in(row(1, "10.01.2027", DUB)) is None
    assert announced_in("<html></html>") is None


def test_a_season_names_its_announced_episodes():
    season = AniworldSeason(f"{BASE}/example/staffel-1")
    season._AniworldSeason__html = row(1, css="") + row(2, "10.01.2027") + row(3)
    assert season.upcoming == {
        f"{BASE}/example/staffel-1/episode-2": "2027-01-10",
        f"{BASE}/example/staffel-1/episode-3": "",
    }


@pytest.fixture
def store(monkeypatch, tmp_path):
    folder = tmp_path / "announced"
    monkeypatch.setattr(announced, "ANIWORLD_CONFIG_DIR", str(folder))
    monkeypatch.setattr(announced, "_known", None)
    monkeypatch.setattr(announced, "_failed", {})
    monkeypatch.setattr(announced, "_worker", None)
    monkeypatch.setattr(completeness, "_pace", lambda *args: None)


def items(*names):
    return [{"title": name, "url": f"{BASE}/{name}"} for name in names]


def test_announced_titles_come_last_by_day(store, monkeypatch):
    days = {"late": "2027-02-01", "open": "", "out": None, "soon": "2027-01-10"}
    monkeypatch.setattr(announced, "_read", lambda url: days[url.rsplit("/", 1)[1]])
    shelf = items(*days)

    first, checking = announced.mark(shelf)
    assert checking
    assert {item["title"] for item in first} == set(days)

    announced._worker.join(5)
    marked, checking = announced.mark(shelf)
    assert not checking
    assert [item["title"] for item in marked] == ["out", "soon", "late", "open"]
    assert "upcoming" not in marked[0]
    assert marked[1]["upcoming"] == "2027-01-10"

    monkeypatch.setattr(announced, "_known", None)  # after a restart
    assert announced.mark(shelf) == (marked, False)


def test_a_page_that_fails_is_left_alone_for_a_while(store, monkeypatch):
    calls = []

    def fail(url):
        calls.append(url)
        raise OSError("down")

    monkeypatch.setattr(announced, "_read", fail)
    announced.mark(items("example"))
    announced._worker.join(5)
    assert announced.mark(items("example")) == (items("example"), False)
    assert len(calls) == 1


def test_other_addresses_are_never_read(store, monkeypatch):
    monkeypatch.setattr(announced, "_read", lambda url: pytest.fail(url))
    shelf = [{"title": "X", "url": "https://x"}, {"title": "Y"}]
    assert announced.mark(shelf) == (shelf, False)
    assert announced._worker is None


def test_when_a_page_is_read_again(store):
    now = time.time()
    today = date.today()
    announced._load().update(
        out={"date": None, "at": 0},
        soon={"date": (today + timedelta(days=9)).isoformat(), "at": now - 2 * 3600},
        due={"date": today.isoformat(), "at": now - 2 * 3600},
        old={"date": "", "at": now - 7 * 3600},
    )
    due = [url for url in ("out", "soon", "due", "old") if announced._due(url, now)]
    assert due == ["due", "old"]
