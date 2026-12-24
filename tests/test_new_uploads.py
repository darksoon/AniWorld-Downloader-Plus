"""Films on the lists of latest uploads are looked at right away."""

import json

import pytest

from aniworld_plus import search
from aniworld_plus.web import db, new_uploads, paths, upgrades
from aniworld_plus.web import library_upgrades as lib

DETAIL = {
    "titles": ["Ponyo - Das große Abenteuer am Meer", "Ponyo"],
    "year": 2008,
    "imdb": "tt0876563",
}


def upload(key="1:1", title="Ponyo", year=2008, **more):
    return {"key": key, "title": title, "year": year, **more}


@pytest.fixture(autouse=True)
def _own_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(new_uploads, "_path", lambda: tmp_path / "seen.json")


@pytest.fixture
def feed(monkeypatch):
    uploads = []
    monkeypatch.setattr(new_uploads, "FEEDS", {"moflix": lambda: list(uploads)})
    return uploads


def test_an_upload_counts_once(feed):
    feed.append(upload())
    hits, lists = new_uploads.fresh({5: DETAIL})
    assert hits == {5: [("moflix", "1:1")]}
    new_uploads.remember(lists)
    assert new_uploads.fresh({5: DETAIL})[0] == {}
    feed[0] = upload("1:2")  # the same film with a new video
    assert list(new_uploads.fresh({5: DETAIL})[0]) == [5]


def test_a_film_that_was_not_searched_stays_open(feed):
    feed.append(upload())
    hits, lists = new_uploads.fresh({5: DETAIL})
    new_uploads.remember(lists, hits.values())
    assert list(new_uploads.fresh({5: DETAIL})[0]) == [5]


@pytest.mark.parametrize(
    ("found", "fits"),
    [
        (upload(year=2009), True),
        (upload(year=2015), False),
        (upload(year=0), True),
        (upload(title="Totoro"), False),
        (upload(title="Anders", imdb_id="tt0876563"), True),
        (upload(imdb_id="tt0000001"), False),
    ],
)
def test_which_upload_is_the_film(feed, found, fits):
    feed.append(found)
    assert bool(new_uploads.fresh({5: DETAIL})[0]) is fits


def test_a_list_that_fails_keeps_what_was_seen(feed, monkeypatch):
    feed.append(upload())
    new_uploads.remember(new_uploads.fresh({5: DETAIL})[1])

    def broken():
        raise RuntimeError("down")

    working = new_uploads.FEEDS["moflix"]
    monkeypatch.setitem(new_uploads.FEEDS, "moflix", broken)
    hits, lists = new_uploads.fresh({5: DETAIL})
    assert (hits, lists) == ({}, {})
    new_uploads.remember(lists)
    monkeypatch.setitem(new_uploads.FEEDS, "moflix", working)
    assert new_uploads.fresh({5: DETAIL})[0] == {}


def test_without_watched_films_no_site_is_asked(monkeypatch):
    monkeypatch.setattr(
        new_uploads, "FEEDS", {"moflix": lambda: pytest.fail("asked the site")}
    )
    assert new_uploads.fresh({}) == ({}, {})


def test_moflix_list_without_series(monkeypatch):
    items = [
        {"id": 1, "name": "Ponyo", "year": 2008, "primary_video": {"id": 9}},
        {"id": 2, "name": "Chicago P.D.", "is_series": True},
        {"id": 3, "name": "Ohne Video", "year": None, "primary_video": None},
    ]
    monkeypatch.setattr(
        search, "_moflix_json", lambda path: {"channel": {"content": {"data": items}}}
    )
    assert [(u["key"], u["year"]) for u in new_uploads._moflix()] == [
        ("1:9", 2008),
        ("3:None", 0),
    ]


def test_megakino_feed(monkeypatch):
    page = (
        "<rss><title>MegaKino</title>"
        '<item turbo="true"><title>Tom &amp; Jerry</title>'
        "<link>https://megakino33.com/films/66-tom.html</link>"
        "<pubDate>Wed, 23 Dec 2026 10:16:43 +0100</pubDate></item>"
        "<item><title><![CDATA[Ponyo]]></title>"
        "<link>https://megakino33.com/films/67-ponyo.html</link></item>"
        "<item><title></title></item></rss>"
    )
    monkeypatch.setattr(search, "_fetch_megakino_page", lambda path: (page, "x"))
    assert [(u["key"], u["title"]) for u in new_uploads._megakino()] == [
        ("66:Wed, 23 Dec 2026 10:16:43 +0100", "Tom & Jerry"),
        ("67:", "Ponyo"),
    ]


def test_an_uploaded_film_does_not_wait_for_its_turn(feed, tmp_path, monkeypatch):
    db.init_db()
    monkeypatch.setattr(paths, "scan_bases", list)
    monkeypatch.setattr(lib, "scan", lambda: 0)
    for name in ("Ponyo", "Totoro"):
        entry_id = upgrades._upsert(
            "library",
            tmp_path / f"{name}.mkv",
            title=name,
            source_url="",
            label="720p",
            detail=json.dumps({"reason": "low", "titles": [name], "year": 2008}),
        )
        upgrades._update(entry_id, checked_at=upgrades._now())
    asked = []
    monkeypatch.setattr(
        lib, "find", lambda d: asked.append(d["titles"][0]) or (None, [], True)
    )
    lib.run()
    assert asked == []
    feed.append(upload())
    lib.run()
    lib.run()
    assert asked == ["Ponyo"]
    feed[0] = upload("1:2")
    lib.run(limit=0)  # no room in this run: open for the next one
    lib.run()
    assert asked == ["Ponyo", "Ponyo"]
