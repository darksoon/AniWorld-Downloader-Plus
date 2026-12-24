"""ARD, ZDF, ARTE and the others through MediathekViewWeb."""

import pytest

from aniworld_plus import search
from aniworld_plus.models.mediathek import (
    MediathekEpisode,
    MediathekSeason,
    MediathekSeries,
    api,
)
from aniworld_plus.providers import normalize_url, resolve_provider
from aniworld_plus.web import media, sitesearch
from aniworld_plus.web import requests as download_requests


def entry(title, topic="Charité", channel="ARD", minutes=48, **more):
    name = f"{channel}-{title}".replace(" ", "_")
    return {
        "channel": channel,
        "topic": topic,
        "title": title,
        "description": "",
        "timestamp": 1000,
        "duration": minutes * 60,
        "url_website": f"https://www.ardmediathek.de/{name}",
        "url_video": f"https://cdn.example/{name}_sd.mp4",
        "url_video_hd": f"https://cdn.example/{name}_hd.mp4",
        **more,
    }


LIST = [
    entry("Folge 2: Kaiserwetter (S01/E02)"),
    entry("Folge 2: Kaiserwetter (S01/E02) (Audiodeskription)"),
    entry("Folge 1: Barmherzigkeit (S01/E01)", channel="MDR"),
    entry("Folge 1: Barmherzigkeit (S01/E01)"),
    entry("Folge 7: Neuanfang (S02/E01)"),
    entry("Folge 1: Anders (S01/E01)", topic="Charité 1943"),
    entry("Baum fällt", topic="Tatort", minutes=88),
    entry("Tatort: Baum fällt", topic="Tatort", channel="WDR", minutes=88),
    entry("Väterchen Frost (2019)", topic="Tatort", minutes=88),
    entry("Trailer: Väterchen Frost", topic="Tatort", minutes=20),
    entry(
        "Weihnachts-Männer",
        topic="Filme in der ARD",
        minutes=88,
        description="Spielfilm Deutschland/Österreich 2015 Auf frischer Tat",
    ),
    entry("Gorilles (mit Untertitel)", topic="Tatort", channel="ARTE.DE"),
    entry("Gorilles", topic="Tatort", channel="ARTE.FR"),
]


@pytest.fixture(autouse=True)
def site(monkeypatch):
    """The API: every word of the query has to be in one of its fields."""
    asked = []

    class Answer:
        def __init__(self, found, offset):
            self.found, self.offset = found, offset

        def raise_for_status(self):
            pass

        def json(self):
            total = {"totalResults": len(self.found)}
            part = self.found[self.offset : self.offset + api.PAGE]
            return {"err": None, "result": {"results": part, "queryInfo": total}}

    def post(url, data=None, **_kwargs):
        import json

        body = json.loads(data)
        asked.append(body)
        found = [
            item
            for item in LIST
            if item["duration"] >= body.get("duration_min", 0)
            and all(
                word in " ".join(item[f] for f in q["fields"]).casefold()
                for q in body["queries"]
                for word in q["query"].casefold().split()
            )
        ]
        return Answer(found, body["offset"])

    from aniworld_plus import config

    monkeypatch.setattr(config.GLOBAL_SESSION, "post", post)
    monkeypatch.setattr(api, "picture", lambda page: f"{page}.jpg")
    monkeypatch.setattr(api, "_cache", {})
    return asked


def test_a_series_has_its_seasons_and_the_best_source_of_each_episode():
    series = MediathekSeries(api.series_url("Charité"))
    assert [(s.season_number, s.episode_count) for s in series.seasons] == [
        (1, 2),
        (2, 1),
    ]
    first = series.seasons[0].episodes[0]
    assert first.title_de == "Barmherzigkeit"
    assert first.programme.channel == "ARD"  # not the repeat of MDR
    assert first.stream_url.endswith("_hd.mp4")
    assert first._file_name == "Charité S01E01"


def test_an_episode_survives_the_queue_that_keeps_only_its_address():
    kept = MediathekSeries(api.series_url("Charité")).seasons[1].episodes[0].url
    again = MediathekEpisode(kept, selected_language="German Sub")
    again.selected_provider = "VOE"  # the default of the settings
    assert (again.season_number, again.episode_number) == (2, 1)
    assert again.title_de == "Neuanfang"
    assert again.selected_language == "German Dub"
    assert again.selected_provider == "Mediathek"
    assert again.stream_url.endswith("_hd.mp4")


def test_a_film_takes_its_year_from_the_title_or_the_description():
    film = MediathekEpisode(api.single_url("Filme in der ARD", "Weihnachts-Männer"))
    assert film.is_movie
    assert film._file_name == "Weihnachts-Männer (2015)"
    tatort = MediathekEpisode(api.single_url("Tatort", "Väterchen Frost"))
    assert tatort._file_name == "Tatort - Väterchen Frost (2019)"


def test_what_zdf_adds_to_the_title_becomes_the_year(site):
    name = "The Convert – Krieg der Māori"
    LIST.append(
        entry(f"{name} - Spielfilm, Großbritannien/Neuseeland 2023", topic="Spielfilm")
    )
    try:
        film = MediathekEpisode(api.single_url("Spielfilm", name))
        assert film._file_name == f"{name} (2023)"
        assert "Māori" not in site[-1]["queries"][0]["query"]
    finally:
        LIST.pop()


@pytest.mark.parametrize(
    ("channel", "description", "year"),
    [
        ("ARD", "Spielfilm Deutschland/Österreich 2023 Die Nina", 2023),
        ("ARD", "Italienischer Spielfilm von 1976 Während", 1976),
        ("ARD", "Komödie Deutschland 2019 Eifelwirtin", 2019),
        ("ARD", "Deutschland 2010 / Für Anne", 2010),
        ("ARD", "Im Sommer 1946 wird die Kleine", None),
        ("ZDF", "Köln, 1975: Katharina - eine Frau (1975)", None),
        ("ARTE.DE", "Gewalt. – Roman Polanskis Thriller (1974) erhielt", 1974),
        ("ARTE.DE", "Flucht ... – Film von Henry Hathaway von 1957 mit", 1957),
        ("ARTE.DE", "Die Surrealistin Leonora Carrington (1917-2011)", None),
        ("ARTE.DE", "Köln, 1975: Katharina", None),
    ],
)
def test_the_year_in_a_description(channel, description, year):
    found = api._programme(entry("Film", channel=channel, description=description))
    assert found.year == year


def test_a_programme_that_expired_says_so():
    gone = MediathekEpisode(api.single_url("Tatort", "Lange her"))
    with pytest.raises(ValueError, match="No longer in the Mediathek"):
        _ = gone.stream_url


@pytest.mark.parametrize(
    ("title", "wanted"),
    [
        ("Film (Audiodeskription)", False),
        ("Film (AD)", False),
        ("Film (Gebärdensprache)", False),
        ("Film (ÖGS)", False),
        ("Film (Video in klarer Sprache)", False),
        ("Film (Originalversion)", False),
        ("Trailer: Film", False),
        ("Film (Englisch)", False),
        ("Station 43 - الجزء 1", False),
        ("Der Trailerpark", True),
        ("Film", True),
    ],
)
def test_versions_for_a_special_audience_are_left_out(title, wanted):
    assert bool(api._programme(entry(title))) is wanted


@pytest.mark.parametrize(
    "change",
    [
        {"url_video": "", "url_video_hd": ""},
        {"url_video": "", "url_video_hd": "file:///etc/passwd"},
        {"channel": "ARTE.FR"},
        {"duration": 60},
        {"duration": ""},
        {"title": None},
    ],
)
def test_entries_that_cannot_be_used_are_skipped(change):
    assert api._programme({**entry("Film"), **change}) is None


@pytest.mark.parametrize("name", ["X (S03/E06)", "X (Staffel 3, Folge 6)"])
def test_the_number_of_an_episode(name):
    found = api._programme(entry(name))
    assert (found.title, found.season, found.number) == ("X", 3, 6)


def test_without_full_hd_the_other_file_is_taken():
    found = api._programme({**entry("Film"), "url_video_hd": ""})
    assert found.video.endswith("_sd.mp4")


@pytest.mark.parametrize(
    "title",
    ["Krieg & Frieden", "Was? Wie #1", "AC/DC = 100 %", "Und dann...", "Ö+ü, ß"],
)
def test_any_title_fits_into_an_address(title):
    url = api.single_url("Doku & mehr", title)
    assert " " not in url
    assert api.parse_url(url)["titel"] == title
    assert api.parse_url(url)["thema"] == "Doku & mehr"
    assert normalize_url(url) == url
    assert resolve_provider(url).name == "Mediathek"
    assert download_requests._place(url)[0] == "Mediathek"


def test_series_season_and_episode_addresses_are_told_apart():
    provider = resolve_provider(api.series_url("Charité"))
    series, season, episode = (
        api.series_url("Charité"),
        api.series_url("Charité", 1),
        api.series_url("Charité", 1, 2),
    )
    assert provider.series_pattern.fullmatch(series)
    assert not provider.series_pattern.fullmatch(season)
    assert provider.season_pattern.fullmatch(season)
    assert not provider.season_pattern.fullmatch(episode)
    assert provider.episode_pattern.fullmatch(episode)
    with pytest.raises(ValueError):
        resolve_provider("https://mediathekviewweb.de/")
    with pytest.raises(ValueError):
        MediathekSeries("https://example.com/#query=a&sendung=b")


def test_a_season_is_not_mixed_up_with_another_series():
    other = MediathekSeries(api.series_url("Charité 1943"))
    season = MediathekSeason(api.series_url("Charité", 1), series=other)
    assert season.series.title == "Charité"


def test_a_request_only_takes_episodes_of_its_series():
    charite = api.series_url("Charité")
    data = {"series_url": charite, "title": "T"}
    assert download_requests._clean(data, [api.series_url("Charité", 1, 2)])
    for wrong in (
        api.series_url("Charité 1943", 1, 1),
        api.single_url("Charité", "Charité"),
    ):
        with pytest.raises(download_requests.RequestError):
            download_requests._clean(data, [wrong])


def test_search_lists_a_series_once_and_the_same_film_once():
    found = search.query_mediathek("Charité")
    assert [hit["title"] for hit in found] == ["Charité", "Charité 1943"]
    found = search.query_mediathek("tatort")
    assert sorted(hit["title"] for hit in found) == [
        "Tatort - Baum fällt",
        "Tatort - Väterchen Frost",
    ]
    assert all(hit["poster_url"].endswith(".jpg") for hit in found)


def test_browsing_a_genre(site):
    assert {g["slug"] for g in sitesearch.genres("mediathek")} == set(
        search.MEDIATHEK_GENRES
    )
    results, more = sitesearch.genre_results("mediathek", "filme", 31)
    assert [hit["title"] for hit in results] == ["Weihnachts-Männer"]
    assert not more
    assert site[-1]["duration_min"] == 70 * 60
    with pytest.raises(ValueError):
        search.query_mediathek(genre="nope")
    assert search.query_mediathek("  ") == []


def test_the_same_question_is_asked_once(site):
    search.query_mediathek("tatort")
    search.query_mediathek("tatort")
    assert len(site) == 1


def test_slow_pictures_do_not_hold_up_the_search(monkeypatch):
    import threading

    stuck = threading.Event()
    monkeypatch.setattr(api, "PICTURE_SECONDS", 0.05)
    monkeypatch.setattr(api, "picture", lambda page: stuck.wait(5) and "x")
    try:
        found = search.query_mediathek("tatort")
    finally:
        stuck.set()
    assert len(found) == 2
    assert {hit["poster_url"] for hit in found} == {""}


def test_a_film_can_replace_a_worse_file():
    from aniworld_plus.web import library_upgrades as lib

    detail = {"titles": ["Weihnachts-Männer"], "year": 2015}
    missed = []
    [(fit, _url, episode)] = lib._pages("mediathek", detail, missed)
    assert (fit, missed) == ("exact", [])
    assert lib._page_runtime("mediathek", episode) == 88
    assert lib._german_providers("mediathek", episode) == ["Mediathek"]
    assert not list(lib._pages("mediathek", {**detail, "year": 1999}, missed))
    # without a year on the page the length has to settle it
    detail = {"titles": ["Tatort - Baum fällt"], "year": 2026}
    [(fit, _url, _episode)] = lib._pages("mediathek", detail, missed)
    assert fit == "part"


@pytest.fixture
def more():
    """Entries for one test only."""
    before = len(LIST)
    yield LIST.extend
    del LIST[before:]


def test_a_long_series_is_read_to_its_end(monkeypatch, more, site):
    monkeypatch.setattr(api, "PAGE", 4)
    more([entry(f"Teil (S01/E{n:02d})", topic="Freundschaft") for n in range(1, 15)])
    series = MediathekSeries(api.series_url("Freundschaft"))
    assert series.seasons[0].episode_count == 14
    assert {body["offset"] for body in site} == {0, 4, 8, 12}


def test_season_and_episode_zero(more):
    more([entry("Null (S00/E00)", topic="Null"), entry("Eins (S00/E01)", topic="Null")])
    [season] = MediathekSeries(api.series_url("Null")).seasons
    assert (season.season_number, season.episode_count) == (0, 2)
    first = MediathekEpisode(season.episodes[0].url)
    assert (first.season_number, first.episode_number) == (0, 0)
    assert first.title_de == "Null"


def test_episodes_all_called_like_the_series_are_told_apart_by_the_day(more):
    more(
        [
            entry("Rosen", topic="Rosen", timestamp=day * 86400, description=f"{day}")
            for day in (1, 2, 3)
        ]
    )
    found = search.query_mediathek("rosen")
    assert [hit["title"] for hit in found] == [
        f"Rosen - Rosen vom 0{n}.01.1970".removeprefix("Rosen - ") for n in (2, 3, 4)
    ]
    for hit, text in zip(found, "123", strict=True):
        assert resolve_provider(hit["url"]).name == "Mediathek"
        assert MediathekEpisode(hit["url"]).programme.description == text


def test_a_repeat_of_the_same_film_is_one_hit(more):
    more([entry("Film X", topic="Kino", timestamp=day * 86400) for day in (1, 9)])
    [hit] = search.query_mediathek("film x")
    assert "datum" not in hit["url"]


def test_one_number_for_several_programmes_is_no_number(more):
    more(
        [
            entry("Die Pyramiden (S01/E01)", topic="Wissen"),
            entry("Haie im Atlantik (S01/E01)", topic="Wissen"),
            entry("Vulkane (S01/E02)", topic="Wissen"),
            entry("Wissen: Vulkane (S01/E02)", topic="Wissen"),
        ]
    )
    found = {hit["title"]: hit["url"] for hit in search.query_mediathek("wissen")}
    assert set(found) == {
        "Wissen",
        "Wissen - Die Pyramiden",
        "Wissen - Haie im Atlantik",
    }
    assert MediathekEpisode(found["Wissen - Haie im Atlantik"]).programme
    [season] = MediathekSeries(found["Wissen"]).seasons
    assert [e.episode_number for e in season.episodes] == [2]


@pytest.mark.parametrize("broken", [None, 7, {"title": "X", "topic": "X"}])
def test_a_broken_entry_does_not_cost_the_list(more, broken):
    bad = {**entry("Kaputt"), "url_video_hd": "http://[bad"}
    found = [api._readable(e) for e in (broken, bad, {**bad, "url_video_hd": 5})]
    assert found == [None, None, None]


def test_an_answer_without_a_list(monkeypatch):
    from aniworld_plus import config

    class Odd:
        def raise_for_status(self):
            pass

        def json(self):
            return {"err": ["no"], "result": None}

    monkeypatch.setattr(config.GLOBAL_SESSION, "post", lambda *a, **k: Odd())
    with pytest.raises(ValueError, match="no usable list"):
        api.query("tatort")


def test_the_cache_does_not_grow_without_end():
    for n in range(api.CACHE_ENTRIES + 5):
        api.query(f"x{n}")
    assert len(api._cache) == api.CACHE_ENTRIES


def test_a_part_of_several_keeps_its_number_in_the_file_name():
    film = MediathekEpisode(api.single_url("Fernsehfilm", "Macht (1/2)"))
    assert film.title_cleaned == "Macht (Teil 1 von 2)"


def test_the_queue_command_takes_an_episode_for_what_it_is():
    from types import SimpleNamespace

    from aniworld_plus.cli.commands import queue

    series, season, episode, film = (
        api.series_url("Charité"),
        api.series_url("Charité", 1),
        api.series_url("Charité", 1, 2),
        api.single_url("Tatort", "Baum fällt"),
    )
    asked = []

    def get(path, **query):
        asked.append((path, query["url"]))
        return {"episodes": [{"url": episode}], "seasons": [{"url": season}]}

    ctx = SimpleNamespace(client=SimpleNamespace(get=get))
    assert queue.expand(ctx, episode) == (series, [episode], 0)
    assert queue.expand(ctx, film) == (film, [film], 0)
    assert asked == []
    assert queue.expand(ctx, season) == (series, [episode], 0)
    assert asked == [("episodes", season)]


def test_discord_gets_films_or_series_not_both(monkeypatch):
    monkeypatch.setattr(sitesearch, "MOVIE_SITES", ("mediathek",))
    monkeypatch.setattr(sitesearch, "SERIES_SITES", ("mediathek",))
    assert not sitesearch.aggregate("charité", "movie")
    assert len(sitesearch.aggregate("charité", "series")) == 2
    assert len(sitesearch.aggregate("tatort", "movie")) == 2


def test_the_history_names_episodes_and_films():
    from aniworld_plus.web.history import episode_label

    assert episode_label(api.series_url("Charité", 1, 2)) == "S01E02"
    assert episode_label(api.single_url("Tatort", "Baum fällt")) == "Baum fällt"


def test_files_of_expired_episodes_are_no_wrong_numbers():
    from aniworld_plus.web.completeness import series_orphans

    series = MediathekSeries(api.series_url("Charité"))
    assert series_orphans(series, {(7, 9)}) == []


def test_a_folder_tied_by_hand_is_used(monkeypatch, tmp_path):
    from aniworld_plus.web import db

    series = api.series_url("Charité")
    (tmp_path / "Charité (2017)").mkdir()
    monkeypatch.setattr(
        db, "all_folder_matches", lambda: {"Charité (2017)": {"series_url": series}}
    )
    episode = MediathekEpisode(
        api.series_url("Charité", 1, 2), selected_path=str(tmp_path)
    )
    assert episode._episode_path.parent.parent.name == "Charité (2017)"


def test_a_film_on_disk_is_marked(monkeypatch, tmp_path):
    from aniworld_plus.web import paths
    from aniworld_plus.web.views import api_media

    monkeypatch.setattr(paths, "scan_bases", lambda: [tmp_path])
    film = MediathekEpisode(api.single_url("Tatort", "Baum fällt"))
    assert not api_media._film_on_disk(film)
    film.selected_path = str(tmp_path)
    film._episode_path.parent.mkdir(parents=True, exist_ok=True)
    film._episode_path.write_bytes(b"x")
    assert api_media._film_on_disk(film)


def test_the_web_ui_offers_its_one_source():
    episode = MediathekEpisode(api.single_url("Tatort", "Baum fällt"))
    assert media.provider_map(episode.provider_data) == {"German Dub": ["Mediathek"]}
