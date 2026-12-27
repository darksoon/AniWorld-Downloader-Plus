"""German uploads of the Internet Archive."""

import pytest

from aniworld_plus import search
from aniworld_plus.models.archive import ArchiveEpisode, ArchiveSeries, api
from aniworld_plus.providers import normalize_url, resolve_provider
from aniworld_plus.web import completeness, media, sitesearch
from aniworld_plus.web import requests as download_requests

CATS = "https://archive.org/details/pizza-cats"


def video(name, length="1200.5", **more):
    return {"name": name, "length": length, "size": "5", "source": "original", **more}


ITEMS = {
    "pizza-cats": {
        "metadata": {
            "title": "Samurai Pizza Cats (Deutsch, Unvollständig)",
            "date": "1992-05-10",
            "description": "<b>Folgen:</b> drei &amp; mehr",
        },
        "files": [
            video("39. Die UFO-Entführung.mp4"),
            video("03. Die Geisterbahn.mp4"),
            video("03. Die Geisterbahn.ia.mp4", source="derivative"),
            video("Trailer.mp4", "30"),
            video("geheim.mp4", private="true"),
            {"name": "pizza.jpg", "source": "original"},
        ],
    },
    "golem": {
        "metadata": {"title": "The Golem (1920)", "language": "ger"},
        "files": [
            video("golem.ogv", "1:16:00"),
            video("golem.mp4", source="derivative"),
        ],
    },
    "bad": {"metadata": {"title": "Reichsparteitag"}, "files": [video("a.mp4")]},
    "war": {
        "metadata": {"title": "Ein Film", "year": "1941"},
        "files": [video("a.mp4")],
    },
    "gone": {},
}


@pytest.fixture(autouse=True)
def site(monkeypatch):
    asked = []
    docs = [
        {"identifier": "pizza-cats", "title": ITEMS["pizza-cats"]["metadata"]["title"]},
        {"identifier": "x", "title": "Harmlos", "subject": ["Film", "Erotik"]},
        {"identifier": "Holocaust_Luege", "title": "Harmlos"},
        {"identifier": "old", "title": "1941 - Heimkehr"},
        {"identifier": "../x", "title": "Harmlos"},
        {"identifier": "golem", "title": "The Golem", "year": "1920"},
    ]

    def get(path, params=None):
        asked.append((path, dict(params or [])))
        if path.startswith("metadata/"):
            return ITEMS[path.split("/")[1]]
        return {"response": {"docs": docs}}

    monkeypatch.setattr(api, "_get", get)
    monkeypatch.setattr(api, "_cache", {})
    return asked


def test_an_upload_with_several_videos_is_a_series():
    series = ArchiveSeries(CATS)
    assert (series.title, series.release_year) == ("Samurai Pizza Cats", 1992)
    assert series.description == "Folgen: drei & mehr"
    (season,) = series.seasons
    assert not season.are_movies
    assert [(e.episode_number, e.title_de) for e in season.episodes] == [
        (3, "Die Geisterbahn"),
        (39, "Die UFO-Entführung"),
    ]


def test_an_episode_survives_the_queue_that_keeps_only_its_address(tmp_path):
    url = ArchiveSeries(CATS).seasons[0].episodes[1].url
    assert url == f"{CATS}/39.%20Die%20UFO-Entf%C3%BChrung.mp4"
    episode = resolve_provider(url).episode_cls(url=normalize_url(url))
    episode.selected_path = str(tmp_path)
    episode.selected_provider = "VOE"
    assert episode.selected_provider == "Archive"
    assert episode.provider_attempt_order() == ("Archive",)
    assert episode.stream_url == url.replace("/details/", "/download/")
    assert episode._episode_path.stem == "Samurai Pizza Cats S01E39"


def test_an_upload_with_one_video_is_a_film():
    series = ArchiveSeries("https://archive.org/details/golem")
    (season,) = series.seasons
    (episode,) = season.episodes
    assert season.are_movies
    assert episode.is_movie
    assert episode.runtime_min == 76
    assert episode.stream_url.endswith("/download/golem/golem.ogv")
    assert episode._file_name == "The Golem (1920)"
    assert ArchiveEpisode(series.url).stream_url == episode.stream_url


@pytest.mark.parametrize("name", ["bad", "war", "gone"])
def test_what_is_blocked_or_gone_cannot_be_opened(name):
    with pytest.raises(ValueError):
        ArchiveSeries(f"https://archive.org/details/{name}").title  # noqa: B018


def test_the_search_leaves_out_what_nobody_should_find(site):
    hits = sitesearch.search("archive", 'pizza "cats" OR (x)')
    assert [hit["title"] for hit in hits] == ["Samurai Pizza Cats", "The Golem (1920)"]
    assert hits[0]["url"] == CATS
    query = site[0][1]["q"]
    assert query.startswith("title:(pizza AND cats AND or AND x) AND ")
    assert "-title:(porn*" in query


def test_browsing_only_shows_what_is_old(site):
    for genre in search.ARCHIVE_GENRES:
        search.query_archive(genre=genre)
        assert "TO 1932]" in site[-1][1]["q"]
    with pytest.raises(ValueError):
        search.query_archive(genre="alles")


@pytest.mark.parametrize(
    "title, wanted",
    [
        ("1944 - Der kleine Muck", ("Der kleine Muck", 1944)),
        ("He Man - Zeichentrick - Deutsch", ("He Man", None)),
        ("Mega Man (Vol 1.) (DE, VHS Rip)", ("Mega Man (Vol 1.)", None)),
        ("The Golem (1920)", ("The Golem", 1920)),
        ("Ninja Turtles Staffel 8/Teenage Turtles", ("Ninja Turtles Staffel 8", None)),
        ("1984", ("1984", None)),
        ("Deutsch", ("Deutsch", None)),
    ],
)
def test_what_uploaders_add_to_a_title(title, wanted):
    assert api.title_and_year(title) == wanted


@pytest.mark.parametrize(
    "names, places",
    [
        (["S01/x_S01_E02.mp4", "S02/x_S02_E01.mp4"], [(1, 2), (2, 1)]),
        (
            ["Staffel 8, Folge 01 - A.mp4", "Staffel 8, Folge 2 - B.mp4"],
            [(8, 1), (8, 2)],
        ),
        (["ewedm_01_a.mkv", "ewedm_10_b.mkv"], [(1, 1), (1, 10)]),
        (["Teil A.mp4", "Teil B.mp4"], [(1, 1), (1, 2)]),
        (["1. a.mp4", "1. b.mp4", "bonus.mp4"], [(1, 1), (1, 2), (1, 3)]),
    ],
)
def test_the_numbers_come_from_the_file_names(names, places):
    files = api._number([(name, 1000, 1) for name in names], "x")
    assert [(file.season, file.number) for file in files] == places


@pytest.mark.parametrize(
    "title", ["Sechs Schwestern", "Der Hexer", "Judo", "Bibi Und Tina"]
)
def test_harmless_words_are_not_blocked(title):
    assert not api.blocked(title)


@pytest.mark.parametrize("title", ["Sexy Film", "x.porno.x", "Die_Wochenschau 1942"])
def test_blocked_words(title):
    assert api.blocked(title)


def test_addresses_are_told_apart():
    provider = resolve_provider(CATS)
    assert provider.name == "Archive"
    assert provider.series_pattern.fullmatch(CATS)
    assert provider.season_pattern.fullmatch(f"{CATS}?staffel=2")
    assert provider.episode_pattern.fullmatch(f"{CATS}/a/b%20c.mp4")
    for url in (
        f"{CATS}?x=1",
        "https://archive.org/details/",
        "https://archive.org/x/y",
    ):
        with pytest.raises(ValueError):
            resolve_provider(url)


def test_a_request_only_takes_episodes_of_its_upload():
    place = download_requests._place
    assert download_requests._belongs(place(CATS), place(f"{CATS}/a.mp4"))
    assert not download_requests._belongs(place(CATS), place(f"{CATS}-2/a.mp4"))


def test_it_is_off_unless_switched_on():
    assert "archive" in media.SITES_OFF_BY_DEFAULT
    assert "archive" not in sitesearch.SERIES_SITES + sitesearch.MOVIE_SITES


def test_an_incomplete_upload_does_not_make_files_wrong():
    assert completeness.series_orphans(ArchiveSeries(CATS), {(1, 99)}) == []


def test_the_queue_command_knows_the_addresses():
    from aniworld_plus.cli.commands import queue

    assert queue._is_episode(f"{CATS}/a.mp4")
    assert queue._is_season(f"{CATS}?staffel=1")
    assert not queue._is_episode(CATS)
    assert queue._series_of(f"{CATS}/a.mp4") == CATS
    assert queue._series_of(f"{CATS}?staffel=1") == CATS
