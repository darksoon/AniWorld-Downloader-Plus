"""Double episodes, CLI copy helpers and language sampling."""

from pathlib import Path

import pytest

from aniworld_plus.web import autosync, filehealth
from aniworld_plus.web.media import episode_files_in_folder, episode_keys


@pytest.mark.parametrize(
    "name, keys",
    [
        ("Show S01E01.mkv", [(1, 1)]),
        ("Show S01E01E02.mkv", [(1, 1), (1, 2)]),
        ("Show S01E01-E02.mkv", [(1, 1), (1, 2)]),
        ("Show S01E01-E03.mkv", [(1, 1), (1, 2), (1, 3)]),
        ("Show S01E01-03.mkv", [(1, 1), (1, 2), (1, 3)]),
        ("Show.S01E01-1080p.mkv", [(1, 1)]),
        ("Show.S01E05-720p.WEB.mkv", [(1, 5)]),
        ("Show S01E05E99.mkv", [(1, 5)]),
        ("Show S01E05-E04.mkv", [(1, 5)]),
        ("Show S02E10-pt1.mkv", [(2, 10)]),
        ("Show S01E01-2019.mkv", [(1, 1)]),
        ("no marker.mkv", []),
    ],
)
def test_episode_keys(name, keys):
    assert episode_keys(name) == keys


def test_a_double_episode_counts_for_both_numbers(tmp_path):
    (tmp_path / "Show S01E01E02.mkv").write_bytes(b"x")
    (tmp_path / "Show S01E03.mkv").write_bytes(b"x")
    found = episode_files_in_folder(tmp_path)
    assert set(found) == {(1, 1), (1, 2), (1, 3)}


def test_a_double_episode_is_judged_once_and_never_short(tmp_path, monkeypatch):
    names = [f"Show S01E{n:02d}.mkv" for n in range(3, 8)] + ["Show S01E01E02.mkv"]
    for name in names:
        (tmp_path / name).write_bytes(b"x")
    files = episode_files_in_folder(tmp_path)

    def probe(path, cached_only=False, fresh=False):
        double = "E01E02" in Path(path).name
        return {
            "duration": 2800.0 if double else 1400.0,
            "has_video": 1,
            "has_audio": 0 if double else 1,
            "error": None,
        }

    monkeypatch.setattr(filehealth, "probe", probe)
    monkeypatch.setattr(filehealth, "available", lambda: True)
    problems = filehealth.folder_problems(tmp_path, files)
    broken = [p for p in problems if p["kind"] == "broken"]
    assert len(broken) == 1 and broken[0]["reason"] == "no-audio"
    assert not [p for p in problems if p["kind"] == "duplicate"]


def test_languages_follow_most_files(tmp_path, monkeypatch):
    for season in (1, 2, 3):
        folder = tmp_path / f"Season {season}"
        folder.mkdir()
        (folder / f"Show S0{season}E01.mkv").write_bytes(b"x")
    labels = {
        "Show S01E01.mkv": {"German Sub"},
        "Show S02E01.mkv": {"German Dub"},
        "Show S03E01.mkv": {"German Dub"},
    }
    monkeypatch.setattr(autosync, "_language_cache", {})
    monkeypatch.setattr(
        autosync, "languages_from_probe", lambda path: labels[Path(path).name]
    )
    assert autosync.detect_languages(tmp_path) == {"German Dub"}


def test_a_multidub_folder_keeps_every_language(tmp_path, monkeypatch):
    for n in (1, 2):
        (tmp_path / f"Show S01E0{n}.mkv").write_bytes(b"x")
    monkeypatch.setattr(autosync, "_language_cache", {})
    monkeypatch.setattr(
        autosync, "languages_from_probe", lambda path: {"German Dub", "English Dub"}
    )
    assert autosync.detect_languages(tmp_path) == {"German Dub", "English Dub"}


# ------------------------------------------------------------- audit fixes
from types import SimpleNamespace

from aniworld_plus.models.common import numbering
from aniworld_plus.web import completeness


def _plain_episodes(season_number, count):
    season = SimpleNamespace(season_number=season_number)
    return [
        SimpleNamespace(
            url=f"https://aniworld.to/anime/stream/show/staffel-{season_number}/episode-{n}",
            episode_number=n,
            season=season,
        )
        for n in range(1, count + 1)
    ]


def test_a_double_episode_owns_both_episodes(tmp_path, monkeypatch):
    monkeypatch.setattr(numbering, "_read_sources", lambda paths: {})
    (tmp_path / "Show - S01E01-E02 - T.mkv").write_bytes(b"x")
    (tmp_path / "Show - S01E03 - T.mkv").write_bytes(b"x")
    have = episode_files_in_folder(tmp_path)
    episodes = _plain_episodes(1, 4)
    owners = numbering.downloaded_episode_owners(episodes, have, strict=False)
    assert set(owners.values()) == {e.url for e in episodes[:3]}


@pytest.mark.parametrize(
    "name",
    [
        "Show.S01E01-10bit.x265.mkv",
        "Show - S01E03-10Bit-HEVC.mkv",
        "Show.S01E05-08bit.mkv",
        "Show.S01E15-24fps.mkv",
        "Show.S01E50-60fps.mkv",
        "Show.S01E41-48Hz.mkv",
        "Show.S01E05-10th.Anniversary.mkv",
        "Show.S01E01-02-2024.mkv",
        "Show.S01E715-720.HDTV.mkv",
        "[Grp] Show - S01E05-10 [1080p].mkv",
    ],
)
def test_technical_numbers_are_no_episode_range(name):
    assert len(episode_keys(name)) == 1


def test_a_range_is_capped():
    assert len(episode_keys("Show S01E01-E10.mkv")) == 10
    assert episode_keys("Show S01E01-E11.mkv") == [(1, 1)]


def _probe_by_name(table):
    def probe(path, cached_only=False, fresh=False):
        duration, audio = table[Path(path).name]
        return {"duration": duration, "has_video": 1, "has_audio": audio, "error": None}

    return probe


def test_a_double_file_next_to_a_single_one_is_no_duplicate(tmp_path, monkeypatch):
    table = {"Show S01E01E02.mkv": (1400.0, 1), "Show S01E02.mkv": (1400.0, 1)}
    for name in table:
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setattr(filehealth, "probe", _probe_by_name(table))
    monkeypatch.setattr(filehealth, "available", lambda: True)
    problems = filehealth.folder_problems(tmp_path, episode_files_in_folder(tmp_path))
    assert not [p for p in problems if p["kind"] == "duplicate"]


def test_two_copies_of_a_double_file_are_one_duplicate(tmp_path, monkeypatch):
    table = {
        "Show S01E01E02 720p.mkv": (2800.0, 1),
        "Show S01E01E02 1080p.mkv": (2800.0, 1),
    }
    for name in table:
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setattr(filehealth, "probe", _probe_by_name(table))
    monkeypatch.setattr(filehealth, "available", lambda: True)
    problems = filehealth.folder_problems(tmp_path, episode_files_in_folder(tmp_path))
    dups = [p for p in problems if p["kind"] == "duplicate"]
    assert len(dups) == 1 and dups[0]["episode"] == "S01E01+S01E02"


def test_a_cut_off_double_episode_is_short(tmp_path, monkeypatch):
    table = {f"Show S01E{n:02d}.mkv": (1400.0, 1) for n in range(3, 8)}
    table["Show S01E01E02.mkv"] = (1500.0, 1)
    for name in table:
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setattr(filehealth, "probe", _probe_by_name(table))
    monkeypatch.setattr(filehealth, "available", lambda: True)
    problems = filehealth.folder_problems(tmp_path, episode_files_in_folder(tmp_path))
    assert [p["reason"] for p in problems if p["kind"] == "broken"] == ["short"]


def test_extras_do_not_vote_and_a_tie_goes_to_the_newest(tmp_path, monkeypatch):
    import os

    season = tmp_path / "Season 1"
    extras = tmp_path / "extras"
    season.mkdir()
    extras.mkdir()
    (season / "Show S01E01.mkv").write_bytes(b"x")
    (season / "Show S01E02.mkv").write_bytes(b"x")
    os.utime(season / "Show S01E01.mkv", (1, 1))
    (extras / "Show S01E01 trailer.mkv").write_bytes(b"x")
    labels = {
        "Show S01E01.mkv": {"German Sub"},
        "Show S01E02.mkv": {"German Dub"},
        "Show S01E01 trailer.mkv": {"English Dub"},
    }
    monkeypatch.setattr(autosync, "_language_cache", {})
    monkeypatch.setattr(
        autosync, "languages_from_probe", lambda path: labels[Path(path).name]
    )
    assert autosync.detect_languages(tmp_path) == {"German Dub"}


def test_an_empty_probe_is_not_cached(tmp_path, monkeypatch):
    file = tmp_path / "Show S01E01.mkv"
    file.write_bytes(b"x")
    monkeypatch.setattr(autosync, "_language_cache", {})
    answers = [set(), {"German Dub"}]
    monkeypatch.setattr(autosync, "languages_from_probe", lambda path: answers.pop(0))
    assert autosync._cached_languages(file) == set()
    assert autosync._cached_languages(file) == {"German Dub"}


def test_auto_repair_leaves_double_files_alone(monkeypatch):
    monkeypatch.setattr(completeness, "auto_repair_enabled", lambda: True)
    called = []
    monkeypatch.setattr(
        completeness, "repair_reported_file", lambda *a, **k: called.append(a)
    )
    row = {
        "folder": "Show",
        "series_url": "u",
        "manual": True,
        "problems": [
            {"kind": "broken", "reason": "unreadable", "file": "Show S01E01E02.mkv"}
        ],
    }
    assert completeness.auto_repair([row]) == 0 and not called
