"""A show split over two folders in one library is synced as one copy."""

from pathlib import Path

from aniworld_plus.web import autosync


def _candidate(folder, url="https://aniworld.to/anime/stream/show"):
    return {
        "title": "Show",
        "series_url": url,
        "folder": Path(folder),
        "custom_path_id": 1,
        "lang_folder": None,
        "root_name": "Anime",
    }


def _fake(monkeypatch, episodes, languages):
    monkeypatch.setattr(
        autosync, "episodes_in_folder", lambda folder: episodes[folder.name]
    )
    monkeypatch.setattr(
        autosync,
        "detect_languages",
        lambda folder, lang_folder=None: languages[folder.name],
    )


def test_the_fuller_folder_wins(monkeypatch):
    full = _candidate("Show")
    split = _candidate("Show (2025) [imdbid-tt1]")
    _fake(
        monkeypatch,
        {"Show": {(1, n) for n in range(1, 13)}, split["folder"].name: {(2, 10)}},
        {"Show": {"German Dub"}, split["folder"].name: {"German Dub"}},
    )
    assert autosync._one_copy_per_place([split, full]) == [full]


def test_a_folder_without_video_joins_its_neighbour(monkeypatch):
    full = _candidate("Show")
    empty = _candidate("Show (2025)")
    _fake(
        monkeypatch,
        {"Show": {(1, 1)}, "Show (2025)": set()},
        {"Show": {"German Dub"}, "Show (2025)": set()},
    )
    assert autosync._one_copy_per_place([full, empty]) == [full]


def test_dub_and_sub_stay_two_copies(monkeypatch):
    dub = _candidate("Show")
    sub = _candidate("Show (Sub)")
    _fake(
        monkeypatch,
        {"Show": {(1, 1)}, "Show (Sub)": {(1, 1), (1, 2)}},
        {"Show": {"German Dub"}, "Show (Sub)": {"German Sub"}},
    )
    assert autosync._one_copy_per_place([dub, sub]) == [dub, sub]


def test_other_series_and_libraries_are_untouched(monkeypatch):
    one = _candidate("Show")
    other = _candidate("Other", url="https://aniworld.to/anime/stream/other")
    elsewhere = {**_candidate("Show"), "custom_path_id": 2}
    _fake(
        monkeypatch,
        {"Show": {(1, 1)}, "Other": set()},
        {"Show": {"German Dub"}, "Other": set()},
    )
    assert autosync._one_copy_per_place([one, other, elsewhere]) == [
        one,
        other,
        elsewhere,
    ]
