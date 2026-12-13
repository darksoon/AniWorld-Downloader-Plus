"""Reuse an existing library folder instead of a decorated duplicate.

Covers models.common.titles (the matcher shared with the web library) and the
opt-in reuse path in models.common.naming.numbered_episode_path.
"""

from types import SimpleNamespace

import pytest

from aniworld.models.common import naming
from aniworld.models.common.titles import (
    existing_season_folder,
    existing_series_folder,
)

TEMPLATE = (
    "{title} ({year}) [imdbid-{imdbid}]/Season {season}/{title} S{season}E{episode}.mkv"
)


def _fake_episode(root, *, title="A Wild Last Boss Appeared!", season=1):
    return SimpleNamespace(
        series=SimpleNamespace(
            title_cleaned=title, release_year="2025", imdb="tt33258199"
        ),
        season=SimpleNamespace(season_number=season),
        selected_path=str(root),
        selected_language="German Dub",
        _file_extension="mkv",
    )


# --- existing_series_folder -------------------------------------------------


def test_series_folder_single_match(tmp_path):
    (tmp_path / "A Wild Last Boss Appeared!").mkdir()
    assert existing_series_folder(tmp_path, "A Wild Last Boss Appeared!") == (
        tmp_path / "A Wild Last Boss Appeared!"
    )


def test_series_folder_matches_decorated(tmp_path):
    (tmp_path / "Naruto (2002) [imdbid-tt0409591]").mkdir()
    assert existing_series_folder(tmp_path, "Naruto") == (
        tmp_path / "Naruto (2002) [imdbid-tt0409591]"
    )


def test_series_folder_no_match(tmp_path):
    (tmp_path / "Bleach").mkdir()
    assert existing_series_folder(tmp_path, "Naruto") is None


def test_series_folder_prefers_plain_when_ambiguous(tmp_path):
    (tmp_path / "Naruto").mkdir()
    (tmp_path / "Naruto (2002) [imdbid-tt0409591]").mkdir()
    assert existing_series_folder(tmp_path, "Naruto") == tmp_path / "Naruto"


def test_series_folder_two_decorated_is_ambiguous(tmp_path):
    (tmp_path / "Naruto (2002)").mkdir()
    (tmp_path / "Naruto (2007)").mkdir()
    assert existing_series_folder(tmp_path, "Naruto") is None


def test_series_folder_does_not_match_longer_title(tmp_path):
    (tmp_path / "Naruto Shippuden").mkdir()
    assert existing_series_folder(tmp_path, "Naruto") is None


def test_series_folder_missing_base(tmp_path):
    assert existing_series_folder(tmp_path / "nope", "Naruto") is None


# --- existing_season_folder -------------------------------------------------


def test_season_folder_unpadded(tmp_path):
    (tmp_path / "Season 1").mkdir()
    assert existing_season_folder(tmp_path, 1) == tmp_path / "Season 1"


def test_season_folder_prefers_padded(tmp_path):
    (tmp_path / "Season 1").mkdir()
    (tmp_path / "Season 01").mkdir()
    assert existing_season_folder(tmp_path, 1) == tmp_path / "Season 01"


def test_season_folder_staffel(tmp_path):
    (tmp_path / "Staffel 2").mkdir()
    assert existing_season_folder(tmp_path, 2) == tmp_path / "Staffel 2"


def test_season_folder_wrong_number(tmp_path):
    (tmp_path / "Season 2").mkdir()
    assert existing_season_folder(tmp_path, 1) is None


# --- numbered_episode_path integration --------------------------------------


def test_path_reuses_existing_folder_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIWORLD_REUSE_EXISTING_FOLDER", "1")
    monkeypatch.setenv("ANIWORLD_NAMING_TEMPLATE", TEMPLATE)
    series = tmp_path / "A Wild Last Boss Appeared!"
    (series / "Season 1").mkdir(parents=True)
    base, path = naming.numbered_episode_path(_fake_episode(tmp_path), 7)
    assert base == series
    assert path == series / "Season 1" / "A Wild Last Boss Appeared! S01E007.mkv"


def test_path_creates_decorated_folder_when_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("ANIWORLD_REUSE_EXISTING_FOLDER", raising=False)
    monkeypatch.setenv("ANIWORLD_NAMING_TEMPLATE", TEMPLATE)
    (tmp_path / "A Wild Last Boss Appeared!" / "Season 1").mkdir(parents=True)
    base, path = naming.numbered_episode_path(_fake_episode(tmp_path), 7)
    assert base == tmp_path / "A Wild Last Boss Appeared! (2025) [imdbid-tt33258199]"
    assert path.parent.name == "Season 01"


def test_path_keeps_templated_folder_when_present(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIWORLD_REUSE_EXISTING_FOLDER", "1")
    monkeypatch.setenv("ANIWORLD_NAMING_TEMPLATE", TEMPLATE)
    (tmp_path / "A Wild Last Boss Appeared!" / "Season 1").mkdir(parents=True)
    templated = tmp_path / "A Wild Last Boss Appeared! (2025) [imdbid-tt33258199]"
    (templated / "Season 01").mkdir(parents=True)
    base, path = naming.numbered_episode_path(_fake_episode(tmp_path), 7)
    assert base == templated
    assert path.parent == templated / "Season 01"


@pytest.mark.parametrize(
    "folder, title",
    [
        ("Frieren - Beyond Journey's End", "Frieren: Beyond Journey's End"),
        (
            "And You Thought There Is Never a Girl Online_",
            "And you thought there is never a girl online?",
        ),
        ("Dagashi.Kashi", "Dagashi Kashi"),
    ],
)
def test_series_folder_matches_punctuation_another_tool_rewrote(
    tmp_path, folder, title
):
    (tmp_path / folder).mkdir()
    assert existing_series_folder(tmp_path, title) == tmp_path / folder


def test_series_folder_loose_match_must_be_unique(tmp_path):
    (tmp_path / "Frieren - Beyond Journey's End").mkdir()
    (tmp_path / "Frieren Beyond Journeys End").mkdir()
    assert existing_series_folder(tmp_path, "Frieren: Beyond Journey's End") is None


def test_series_folder_loose_match_is_not_a_substring_match(tmp_path):
    (tmp_path / "Bunny Girl Senpai").mkdir()
    assert (
        existing_series_folder(tmp_path, "Rascal Does Not Dream of Bunny Girl Senpai")
        is None
    )


def test_season_zero_uses_a_specials_folder(tmp_path):
    (tmp_path / "Specials").mkdir()
    (tmp_path / "Season 1").mkdir()
    assert existing_season_folder(tmp_path, 0) == tmp_path / "Specials"
    assert existing_season_folder(tmp_path, 1) == tmp_path / "Season 1"
