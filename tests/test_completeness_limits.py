"""The check goes easy on the site and never calls an empty series complete."""

from types import SimpleNamespace

import pytest

from aniworld_plus.web import completeness


def _results(*titles):
    return [{"title": title, "url": title} for title in titles]


@pytest.mark.parametrize(
    "folder, title, found",
    [
        ("Avatar (2005)", "The King's Avatar", False),
        ("Frieren", "Frieren: Beyond Journey's End", True),
        ("Bunny Girl Senpai", "Rascal Does Not Dream of Bunny Girl Senpai", True),
        ("Pet Girl", "The Pet Girl of Sakurasou", True),
        ("Pet.Girl", "The Pet Girl of Sakurasou", True),
    ],
)
def test_a_single_word_has_to_start_the_title(folder, title, found):
    assert bool(completeness._pick(folder, _results(title))) is found


def test_an_empty_series_page_is_an_error(monkeypatch, downloads):
    folder = downloads / "Frost"
    folder.mkdir()
    (folder / "Frost S01E01.mkv").write_bytes(b"x")
    monkeypatch.setattr(
        completeness, "_match_series_url", lambda *a, **k: ("https://x", "Frost", None)
    )
    monkeypatch.setattr(completeness, "_coverage", lambda *a, **k: (0, {}, []))
    row = completeness._check_folder(folder, "Default")
    assert row["status"] == "error"
    assert "no episodes" in row["reason"]


@pytest.fixture
def clock(monkeypatch):
    """A clock that only moves when somebody sleeps."""
    now = [1000.0]
    fake = SimpleNamespace(
        monotonic=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )
    monkeypatch.setattr(completeness, "time", fake)
    monkeypatch.setattr(completeness, "_last_request", 0.0)
    return now


def test_searches_stay_below_thirty_a_minute(monkeypatch, clock):
    at = []
    monkeypatch.setattr(
        completeness, "search_query", lambda keyword: at.append(clock[0]) or []
    )
    for number in range(40):
        completeness._search(f"title {number}")
    assert max(sum(start <= t < start + 60 for t in at) for start in at) <= 30


def test_a_failing_search_is_paused_and_tried_again_later(monkeypatch, clock):
    asked = []

    def broken(keyword):
        asked.append(keyword)
        raise RuntimeError("429")

    monkeypatch.setattr(completeness, "search_query", broken)
    for _ in range(10):
        with pytest.raises(RuntimeError):
            completeness._search("x")
    assert len(asked) == 3 * (1 + len(completeness._RETRY_DELAYS))

    clock[0] += completeness._SEARCH_BREAK + 1
    monkeypatch.setattr(completeness, "search_query", lambda keyword: ["hit"])
    assert completeness._search("x") == ["hit"]
    assert completeness._search_failures == {}


def test_every_season_page_keeps_its_distance(monkeypatch):
    paces = []
    monkeypatch.setattr(completeness, "_pace", lambda *a: paces.append(1))
    seasons = [SimpleNamespace(episodes=[], season_number=n) for n in (1, 2, 3)]
    provider = SimpleNamespace(series_cls=lambda url: SimpleNamespace(seasons=seasons))
    monkeypatch.setattr(completeness, "resolve_provider", lambda url: provider)
    completeness._coverage("https://x", {}, refresh=True)
    assert len(paces) == 3  # the series page, then two more seasons
