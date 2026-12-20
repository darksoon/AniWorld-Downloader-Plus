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
    _total, missing = completeness._coverage(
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
