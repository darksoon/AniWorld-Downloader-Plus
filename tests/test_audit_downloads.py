"""Fixes from the download audit (5.12.28)."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from aniworld_plus.models.common import extraction, hls, naming, paths
from aniworld_plus.models.common.common import clean_title


def _r(lang, name="", default=False):
    return hls._Rendition("https://x/a.m3u8", "aud", lang, name, default)


def test_a_missing_audio_language_is_an_error_not_another_language():
    with pytest.raises(hls.AudioLanguageMissing):
        hls._select_audio_rendition([_r("en", default=True), _r("ja")], "aud", "deu")


def test_the_wanted_audio_language_is_picked():
    chosen = hls._select_audio_rendition(
        [_r("en", default=True), _r("de")], "aud", "deu"
    )
    assert chosen.language == "de"


def test_untagged_tracks_still_fall_back_to_the_default():
    chosen = hls._select_audio_rendition([_r(None, default=True)], "aud", "deu")
    assert chosen.is_default


@pytest.mark.parametrize("title", ["..", ".", " .. ", "a\x00b", "a/b"])
def test_titles_never_step_out_of_the_folder(title):
    cleaned = clean_title(title)
    assert cleaned not in {".", ".."}
    assert "/" not in cleaned and "\x00" not in cleaned


def test_an_empty_title_gives_no_shared_file_name(tmp_path):
    with pytest.raises(ValueError):
        naming.template_path(
            tmp_path,
            "{title} ({year})/{title} ({year}).mkv",
            {"title": "", "year": "2024"},
            is_series=False,
        )


@pytest.mark.parametrize(
    "stream", ["--script=/tmp/x.lua", "file:///etc/passwd", "concat:a|b", "/tmp/x.mp4"]
)
def test_only_web_stream_urls_are_accepted(monkeypatch, stream):
    from aniworld_plus import extractors

    monkeypatch.setitem(
        extractors.provider_functions, "get_direct_link_from_voe", lambda url: stream
    )
    episode = SimpleNamespace(
        selected_provider="VOE", provider_url="https://voe.sx/e/1"
    )
    with pytest.raises(ValueError):
        extraction.resolve_stream_url(episode)


def test_a_copy_across_file_systems_never_leaves_a_cut_file(tmp_path, monkeypatch):
    import errno
    import os
    import shutil

    source = tmp_path / "temp.mkv"
    source.write_bytes(b"x" * 10)
    target = tmp_path / "Show S01E01.mkv"

    def cross(*_a):
        raise OSError(errno.EXDEV, "cross-device")

    def broken(src, dst):
        Path(dst).write_bytes(b"x")
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", cross)
    monkeypatch.setattr(shutil, "copyfile", broken)
    with pytest.raises(KeyboardInterrupt):
        paths.move_into_place(source, target)
    assert not target.exists()
    assert not (tmp_path / "Show S01E01.mkv.part").exists()


@pytest.mark.parametrize("name", ["default", "Audio 1", "Track_02", "AAC Stereo", ""])
def test_a_track_without_a_language_is_taken(name):
    """VOE, live: one track, NAME="default", no LANGUAGE."""
    track = _r("", name, default=True)
    assert hls._select_audio_rendition([track], "aud", "deu") is track


@pytest.mark.parametrize(
    ("language", "name"), [("en", "default"), ("", "English"), ("", "Français")]
)
def test_a_track_in_another_language_is_still_refused(language, name):
    track = _r(language, name, default=True)
    for tracks in ([track], [track, _r("", "default")]):
        with pytest.raises(hls.AudioLanguageMissing):
            hls._select_audio_rendition(tracks, "aud", "deu")


def test_a_missing_language_is_explained():
    from aniworld_plus.web.error_explain import classify

    error = "Download failed for all providers. VOE: no deu audio track in the stream"
    assert classify(error) == "language_missing"
