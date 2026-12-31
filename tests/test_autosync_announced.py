"""Filling gaps leaves out what s.to lists but does not have yet."""

from types import SimpleNamespace

import pytest

from aniworld_plus.models.s_to.season import SerienstreamSeason
from aniworld_plus.models.s_to.series import SerienstreamSeries
from aniworld_plus.web import autosync, ignored_episodes

SERIES = "https://serienstream.to/serie/example"


@pytest.fixture(autouse=True)
def nothing_ignored(monkeypatch):
    monkeypatch.setattr(ignored_episodes, "split", lambda urls: (list(urls), []))


def _season(number, rows):
    season = SerienstreamSeason(
        f"{SERIES}/staffel-{number}", series=SerienstreamSeries(SERIES)
    )
    season._SerienstreamSeason__html = "".join(
        f'<tr class="episode-row"><td><a href="/serie/example/staffel-{number}'
        f'/episode-{episode}">x</a><strong class="episode-title-ger">Folge</strong>'
        '<span class="episode-title-eng">Episode</span></td><td>'
        + "".join(f'<i class="svg-flag-{flag}"></i>' for flag in flags)
        + "</td></tr>"
        for episode, flags in rows.items()
    )
    return season


def _missing(*seasons, language="German Dub"):
    found = autosync._missing_episodes(
        SimpleNamespace(seasons=list(seasons)), set(), language=language
    )
    return [url.removeprefix(f"{SERIES}/") for url in found]


def test_an_announced_episode_without_a_flag_is_not_queued():
    season = _season(1, {1: ["german"], 2: ["english"], 3: [], 4: []})
    assert _missing(season) == ["staffel-1/episode-1"]


def test_a_placeholder_episode_zero_is_not_queued():
    season = _season(2, {0: [], 1: ["german"]})
    assert _missing(season) == ["staffel-2/episode-1"]


def test_a_season_with_only_announced_episodes_is_not_queued():
    assert _missing(_season(1, {1: ["german"]}), _season(2, {1: [], 2: []})) == [
        "staffel-1/episode-1"
    ]


def test_a_listing_without_any_flags_says_nothing_about_languages():
    assert _missing(_season(1, {1: [], 2: []})) == [
        "staffel-1/episode-1",
        "staffel-1/episode-2",
    ]
