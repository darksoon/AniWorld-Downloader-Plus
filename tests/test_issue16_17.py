"""Announced s.to episodes are not missing (#16); partial files can be staged (#17)."""

import errno
import os
from types import SimpleNamespace

from aniworld_plus.models.common import paths
from aniworld_plus.web import completeness


def test_episode_without_a_language_badge_counts_as_not_out_yet(monkeypatch):
    # s.to keys languages by episode number and leaves announced episodes out
    episodes = [
        SimpleNamespace(
            url=f"https://s.to/serie/x/staffel-1/episode-{n}", episode_number=n
        )
        for n in (7, 8)
    ]
    season = SimpleNamespace(episodes=episodes, episode_languages={7: ("German Dub",)})
    series = SimpleNamespace(seasons=[season])
    monkeypatch.setattr(
        completeness,
        "resolve_provider",
        lambda url: SimpleNamespace(series_cls=lambda url: series),
    )
    monkeypatch.setattr(
        completeness, "downloaded_episode_owners", lambda e, h, strict=False: {}
    )
    _total, missing, _ = completeness._coverage(
        "https://s.to/serie/x", set(), refresh=True
    )
    assert missing[episodes[0].url] == ["German Dub"]
    assert missing[episodes[1].url] == []
    loadable, _waiting, unreleased = completeness.split_by_language(
        missing, ["German Dub"]
    )
    assert loadable == [episodes[0].url]
    assert unreleased == [episodes[1].url]


def test_staging_path_stays_beside_the_episode_without_a_temp_dir(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("ANIWORLD_TEMP_DIR", raising=False)
    episode = tmp_path / "Show" / "Show S01E01.mkv"
    assert paths.staging_path(episode, ".temp_full.mkv") == episode.with_suffix(
        ".temp_full.mkv"
    )


def test_staging_path_uses_one_folder_per_episode(monkeypatch, tmp_path):
    temp = tmp_path / "temp"
    monkeypatch.setenv("ANIWORLD_TEMP_DIR", str(temp))
    a = paths.staging_path(tmp_path / "A" / "Ep S01E01.mkv", ".temp_full.mkv")
    b = paths.staging_path(tmp_path / "B" / "Ep S01E01.mkv", ".temp_full.mkv")
    assert a.parent.parent == temp and b.parent.parent == temp
    assert a.parent != b.parent
    assert a.name == "Ep S01E01.temp_full.mkv"
    paths.remove_staging_folder(tmp_path / "A" / "Ep S01E01.mkv")
    assert not a.parent.exists()


def test_move_into_place_copies_across_file_systems(monkeypatch, tmp_path):
    source = tmp_path / "src.mkv"
    source.write_bytes(b"video")
    target = tmp_path / "dst.mkv"
    real_replace = os.replace

    def cross_device(src, dst):
        if str(src) == str(source):
            raise OSError(errno.EXDEV, "cross-device link")
        return real_replace(src, dst)

    monkeypatch.setattr(paths.os, "replace", cross_device)
    paths.move_into_place(source, target)
    assert target.read_bytes() == b"video"
    assert not source.exists()


def test_relative_temp_dir_is_refused():
    import pytest

    from aniworld_plus.web import settings_store

    with pytest.raises(settings_store.SettingsError):
        settings_store.update_settings({"temp_dir": "relative/dir"})


def test_check_one_replaces_only_that_row(monkeypatch, tmp_path):
    folder = tmp_path / "12 12 12"
    folder.mkdir()
    monkeypatch.setattr(
        completeness, "_title_folders", lambda roots=None: [(folder, "Serien", 1)]
    )
    monkeypatch.setattr(completeness, "_root_sites", lambda: None)
    monkeypatch.setattr(completeness, "sites_for_path", lambda pid, sites=None: None)
    seen = {}

    def fake_check(f, where, refresh=False, sites=None, cached_files=False):
        seen["refresh"] = refresh
        return {"folder": f.name, "where": where, "status": "complete", "missing": 0}

    monkeypatch.setattr(completeness, "_check_folder", fake_check)
    saved = {}
    monkeypatch.setattr(completeness, "_save_report", lambda r: saved.update(r))
    monkeypatch.setattr(completeness, "settle_finished_queue", lambda rows: None)
    other = {"folder": "Other", "where": "Serien", "status": "incomplete", "missing": 3}
    old = {
        "folder": "12 12 12",
        "where": "Serien",
        "status": "incomplete",
        "missing": 1,
    }
    completeness._state["report"] = {"results": [old, other]}

    row = completeness.check_one("12 12 12", "Serien")
    assert row["status"] == "complete" and seen["refresh"] is True
    results = {r["folder"]: r for r in saved["results"]}
    assert results["12 12 12"]["status"] == "complete"
    assert results["Other"] == other
    assert saved["missing_episodes"] == 3
    assert completeness.check_one("Unknown", "Serien") is None
    completeness._state["report"] = None


def test_season_with_only_announced_episodes_is_not_missing(monkeypatch):
    # 3 Body Problem: season 1 has badges, season 2 only an announced episode
    s1 = [
        SimpleNamespace(
            url=f"https://s.to/serie/b/staffel-1/episode-{n}", episode_number=n
        )
        for n in (1, 2)
    ]
    s2 = [
        SimpleNamespace(
            url="https://s.to/serie/b/staffel-2/episode-1", episode_number=1
        )
    ]
    series = SimpleNamespace(
        seasons=[
            SimpleNamespace(
                episodes=s1, episode_languages={1: ("German Dub",), 2: ("German Dub",)}
            ),
            SimpleNamespace(episodes=s2, episode_languages={}),
        ]
    )
    monkeypatch.setattr(
        completeness,
        "resolve_provider",
        lambda url: SimpleNamespace(series_cls=lambda url: series),
    )
    monkeypatch.setattr(
        completeness,
        "downloaded_episode_owners",
        lambda e, h, strict=False: {
            i: ep.url for i, ep in enumerate(e) if "staffel-1" in ep.url
        },
    )
    _total, missing, _ = completeness._coverage(
        "https://s.to/serie/b", set(), refresh=True
    )
    assert missing == {s2[0].url: []}
