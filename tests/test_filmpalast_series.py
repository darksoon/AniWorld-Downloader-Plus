"""FilmPalast has one page per episode, each links every episode of its series."""

import pytest

from aniworld_plus.models.filmpalast_to import FilmPalastEpisode
from aniworld_plus.providers import resolve_provider
from aniworld_plus.web.views import api_media

BASE = "https://filmpalast.to/stream/"
SLUGS = ["arcane-s02e01", "arcane-s01e02", "arcane-s01e01", "arcane-s02e09"]


def link(slug):
    return f"""<a  id="staffId_"
                    href="//filmpalast.to/stream/{slug}"
                    class="getStaffelStream"
                    data-sid="0">"""


@pytest.fixture
def page(monkeypatch):
    def build(slug, title, links=()):
        html = f"""<em itemprop="name">{title}</em>
            <li>Ver&ouml;ffentlicht: 2021</li>
            <li class="hostBg rb"> <p class="hostName">VOE HD</p></li>
            <li class="streamPlayBtn clearfix rb">
            <a class="button rb iconPlay" href="https://voe.sx/abc">Play</a></li>
            {"".join(map(link, links))}"""
        monkeypatch.setattr(FilmPalastEpisode, "_html", property(lambda self: html))
        return BASE + slug

    return build


def test_an_episode_is_saved_in_its_series(page, tmp_path):
    url = page("arcane-s02e09", "Arcane S02E09", SLUGS)
    episode = FilmPalastEpisode(url, selected_path=str(tmp_path))
    path = tmp_path / "Arcane" / "Season 02" / "Arcane S02E009.mkv"
    assert episode._episode_path == path
    assert episode._folder_path == path.parent
    assert episode._base_folder == tmp_path / "Arcane"
    assert episode._file_name == "Arcane S02E009"


def test_an_episode_saved_like_a_film_is_found(page, tmp_path):
    url = page("arcane-s02e09", "Arcane S02E09")
    old = tmp_path / "Arcane S02E09 (2021)" / "Arcane S02E09 (2021).mkv"
    old.parent.mkdir()
    old.touch()
    assert FilmPalastEpisode(url, selected_path=str(tmp_path))._episode_path == old


@pytest.mark.parametrize(
    "slug, title",
    [("scream-7", "Scream 7"), ("ocean-s-8", "Ocean's 8"), ("se7en", "Se7en")],
)
def test_a_film_stays_a_film(page, tmp_path, slug, title):
    movie = FilmPalastEpisode(page(slug, title), selected_path=str(tmp_path))
    assert not movie.is_series
    assert movie.series_title is None
    assert movie._episode_path == (tmp_path / f"{title} (2021)" / f"{title} (2021).mkv")


def test_an_episode_does_not_search_for_an_english_page(page):
    episode = FilmPalastEpisode(page("arcane-s02e09", "Arcane S02E09"))
    assert episode.counterpart is None


def test_a_slug_without_a_separator_is_an_episode():
    episode = FilmPalastEpisode(BASE + "narcoss01e10-189")
    assert (episode.season_number, episode.episode_number) == (1, 10)


@pytest.mark.parametrize(
    "slug, title, show, season, number",
    [
        ("extant-s01e07e8", "Extant S01E07E8", "Extant", 1, 7),
        ("extant-s01e09e10", "Extant S01E09E10", "Extant", 1, 9),
        (
            "under-the-dome-s03e01e02",
            "Under the Dome S03E01E02",
            "Under the Dome",
            3,
            1,
        ),
    ],
)
def test_a_double_episode_is_saved_as_its_first(
    page, tmp_path, slug, title, show, season, number
):
    episode = FilmPalastEpisode(page(slug, title), selected_path=str(tmp_path))
    assert (episode.season_number, episode.episode_number) == (season, number)
    assert episode.series_title == show
    assert episode._episode_path == (
        tmp_path
        / show
        / f"Season {season:02d}"
        / f"{show} S{season:02d}E{number:03d}.mkv"
    )


@pytest.mark.parametrize(
    "title, show",
    [
        ("Extant S01E07E8", "Extant"),
        ("Extant S01E07E", "Extant"),
        ("Das Haus am See", "Das Haus am See"),
    ],
)
def test_only_an_episode_marker_is_cut_from_a_title(title, show):
    assert api_media.EPISODE_TITLE_SUFFIX.sub("", title) == show


def test_web_lists_double_episodes(page):
    slugs = [
        f"extant-s01e{number}" for number in ("06", "07e8", "09e10", "11", "12", "13")
    ]
    url = page(slugs[0], "Extant S01E06", slugs)
    episodes = api_media._single_page_episodes(resolve_provider(url), url)
    assert [(e["episode_number"], e["url"].removeprefix(BASE)) for e in episodes] == [
        (number, slug) for number, slug in zip((6, 7, 9, 11, 12, 13), slugs)
    ]


def test_web_lists_every_season_and_episode(page):
    url = page("arcane-s02e09", "Arcane S02E09", SLUGS)
    provider = resolve_provider(url)
    seasons = api_media._single_page_seasons(provider, url)
    assert [
        (s["season_number"], s["episode_count"], s["url"].removeprefix(BASE))
        for s in seasons
    ] == [(1, 2, "arcane-s01e01"), (2, 2, "arcane-s02e01")]
    episodes = api_media._single_page_episodes(provider, seasons[0]["url"])
    assert [(e["episode_number"], e["url"].removeprefix(BASE)) for e in episodes] == [
        (1, "arcane-s01e01"),
        (2, "arcane-s01e02"),
    ]


def test_web_lists_the_page_itself_without_an_episode_list(page):
    url = page("arcane-s02e09", "Arcane S02E09")
    seasons = api_media._single_page_seasons(resolve_provider(url), url)
    assert [(s["season_number"], s["url"]) for s in seasons] == [(2, url)]


def test_web_search_shows_a_series_once():
    results = [
        {"title": title, "url": BASE + slug}
        for title, slug in [
            ("Arcane S02E09", "arcane-s02e09"),
            ("Arcane S02E08", "arcane-s02e08"),
            ("Arcane", "arcane"),
            ("Der Dunkle Kristall: Ära des Widerstands S", "der-kristall-s01e02"),
        ]
    ]
    assert [r["title"] for r in api_media._one_per_show(results)] == [
        "Arcane",
        "Arcane",
        "Der Dunkle Kristall: Ära des Widerstands",
    ]


def test_seasons_stay_apart_without_a_season_in_the_template(
    page, monkeypatch, tmp_path
):
    monkeypatch.setenv("ANIWORLD_NAMING_TEMPLATE", "{title}/{title} E{episode}.mkv")
    names = []
    for season in ("S01", "S02"):
        url = page(f"arcane-{season.lower()}e01", f"Arcane {season}E01")
        episode = FilmPalastEpisode(url, selected_path=str(tmp_path))
        names.append(episode._episode_path.relative_to(tmp_path).as_posix())
    assert names == [
        "Arcane/Arcane E001.mkv",
        "Arcane - Staffel 2/Arcane - Staffel 2 E001.mkv",
    ]


def test_episodes_on_disk_are_ticked(page, tmp_path, monkeypatch):
    from aniworld_plus.web import paths

    monkeypatch.setattr(paths, "scan_bases", lambda: [tmp_path])
    season = tmp_path / "Arcane" / "Season 01"
    season.mkdir(parents=True)
    (season / "Arcane S01E002.mkv").touch()
    url = page("arcane-s01e01", "Arcane S01E01", SLUGS)
    found = api_media._single_page_episodes(resolve_provider(url), url)
    assert [(e["episode_number"], e["downloaded"]) for e in found] == [
        (1, False),
        (2, True),
    ]
