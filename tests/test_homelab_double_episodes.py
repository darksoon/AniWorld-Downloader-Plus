"""Homelab: double episodes, CLI copy helpers and language sampling."""

from pathlib import Path

import pytest

from aniworld.web import autosync, filehealth
from aniworld.web.media import episode_files_in_folder, episode_keys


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
