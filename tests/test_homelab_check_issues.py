"""Partial and cancelled checks, queued episodes, bulk switches (Plus #3 #4 #6 #7)."""

import pytest

from aniworld_plus.web import completeness, db, library, notify_prefs


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    monkeypatch.setattr(completeness, "_pace", lambda *a: None)


def _setup(monkeypatch, tmp_path, names_by_path):
    folders = []
    for path_id, names in names_by_path.items():
        for name in names:
            folder = tmp_path / str(path_id) / name
            folder.mkdir(parents=True)
            folders.append((folder, f"Lib{path_id}", path_id))
    monkeypatch.setattr(completeness, "_title_folders", lambda: list(folders))
    monkeypatch.setattr(
        completeness, "episode_files_in_folder", lambda folder, strict=False: {(1, 1)}
    )
    monkeypatch.setattr(
        completeness,
        "_match_series_url",
        lambda name, refresh=False, site="aniworld": (
            f"https://aniworld.to/anime/stream/{name.lower()}",
            name,
            None,
        ),
    )
    return folders


def test_partial_check_keeps_other_libraries(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, {1: ["A", "B"], 2: ["C"]})
    monkeypatch.setattr(
        completeness, "_coverage", lambda url, have, refresh=False: (1, [], [])
    )
    first = completeness.run_check()
    assert {r["folder"] for r in first["results"]} == {"A", "B", "C"}

    # library 2 now has something missing; only library 2 is checked
    monkeypatch.setattr(
        completeness,
        "_coverage",
        lambda url, have, refresh=False: (
            (3, ["x", "y"], []) if url.endswith("/c") else (1, [], [])
        ),
    )
    report = completeness.run_check(path_ids=[2])
    rows = {r["folder"]: r for r in report["results"]}
    assert set(rows) == {"A", "B", "C"}
    assert rows["C"]["missing"] == 2
    assert rows["A"]["status"] == "complete"
    assert report["partial"] is True


def test_cancel_keeps_what_was_checked(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, {1: ["A", "B", "C"]})
    monkeypatch.setattr(
        completeness, "_coverage", lambda url, have, refresh=False: (1, [], [])
    )
    completeness.run_check()

    calls = []

    def coverage(url, have, refresh=False):
        calls.append(url)
        completeness._cancel.set()  # cancel right after the first title
        return 2, ["z"], []

    monkeypatch.setattr(completeness, "_coverage", coverage)
    report = completeness.run_check()
    assert len(calls) == 1
    assert report["cancelled"] is True
    rows = {r["folder"]: r for r in report["results"]}
    assert set(rows) == {"A", "B", "C"}
    assert rows["A"]["missing"] == 1 and rows["B"]["status"] == "complete"
    assert not completeness._cancel.is_set()


def test_queued_episodes_are_marked(monkeypatch):
    url = "https://aniworld.to/anime/stream/show"
    ep1, ep2 = url + "/staffel-1/episode-1", url + "/staffel-1/episode-2"
    db.add_to_queue(
        title="Show",
        series_url=url,
        episodes=[ep1],
        language="German Dub",
        provider="VOE",
    )
    rows = completeness._with_queued(
        [{"folder": "Show", "series_url": url, "missing_episodes": [ep1, ep2]}]
    )
    assert rows[0]["queued_episodes"] == [ep1]


def test_bulk_switch(monkeypatch):
    monkeypatch.setattr(completeness, "_save_report", lambda report: None)
    rows = [
        {
            "folder": "A",
            "where": "Anime",
            "series_url": "https://aniworld.to/anime/stream/a",
        },
        {
            "folder": "B",
            "where": "Anime",
            "series_url": "https://aniworld.to/anime/stream/b",
        },
    ]
    assert completeness.set_many(rows, "bell", False) == 2
    assert not notify_prefs.is_on("https://aniworld.to/anime/stream/a")
    completeness.set_many(rows, "bell", True)
    assert notify_prefs.is_on("https://aniworld.to/anime/stream/b")
    completeness.set_many(rows, "cloud", False)
    assert db.is_autosync_excluded("https://aniworld.to/anime/stream/a")
    completeness.set_many(rows, "cloud", True)
    assert not db.is_autosync_excluded("https://aniworld.to/anime/stream/a")


def test_title_classification_is_cached(monkeypatch, tmp_path):
    show = tmp_path / "Show"
    (show / "Season 01").mkdir(parents=True)
    (show / "Season 01" / "Show S01E01.mkv").write_bytes(b"x")
    calls = []
    real = library.classify_title
    monkeypatch.setattr(library, "classify_title", lambda t: calls.append(t) or real(t))
    assert library._classify_cached(show) == (True, False)
    # Windows may settle a folder timestamp a moment late: warm up once more
    library._classify_cached(show)
    warm = len(calls)
    assert library._classify_cached(show) == (True, False)
    assert len(calls) == warm
    (show / "Extra").mkdir()  # a new subfolder invalidates the entry
    library._classify_cached(show)
    assert len(calls) == warm + 1
