"""What the audit of downloads and AutoSync found: nothing good may get lost."""

import json
import os
import shutil
import socket
import subprocess
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import niquests
import pytest

from aniworld_plus.extractors.common import ProviderUnavailable
from aniworld_plus.models.common import common, hls
from aniworld_plus.web import (
    autosync,
    completeness,
    db,
    disk_guard,
    filehealth,
    history,
    library,
    media,
    paths,
    schedule,
    settings_store,
    upgrades,
    watchlist,
    worker,
)

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")


@pytest.fixture(autouse=True)
def _tables():
    db.init_db()


# --- a stream with parts missing -------------------------------------------
PLAYLIST = "#EXTM3U\n#EXT-X-TARGETDURATION:4\n{}#EXT-X-ENDLIST\n"


def _segments(monkeypatch, tmp_path, lost, status=404):
    text = PLAYLIST.format("".join(f"#EXTINF:4,\n{n}.ts\n" for n in range(4)))
    monkeypatch.setattr(hls, "_fetch_text", lambda url, headers: text)

    def fetch(url, headers):
        if url.endswith(f"/{lost}.ts"):
            response = SimpleNamespace(status_code=status)
            raise RuntimeError("x") from niquests.HTTPError(response=response)
        return b"x"

    monkeypatch.setattr(hls, "_fetch_bytes", fetch)
    return lambda: hls._download_playlist(
        "https://h/i.m3u8",
        {},
        tmp_path / "x",
        ".v",
        lambda n: hls._ProgressTracker(n, ""),
    )


def test_a_lost_segment_is_told_apart_from_a_failing_downloader(monkeypatch, tmp_path):
    with pytest.raises(hls.SegmentMissing):
        _segments(monkeypatch, tmp_path, 2)()
    with pytest.raises(RuntimeError) as first:
        _segments(monkeypatch, tmp_path, 0)()
    assert not isinstance(first.value, hls.SegmentMissing)
    # a refusal or a dropped connection says nothing about the part
    for status in (403, 503, None):
        with pytest.raises(RuntimeError) as refused:
            _segments(monkeypatch, tmp_path, 2, status)()
        assert not isinstance(refused.value, hls.SegmentMissing)


def test_ffmpeg_is_not_asked_for_a_stream_with_a_lost_segment(monkeypatch, tmp_path):
    def lost(*args, **kwargs):
        raise hls.SegmentMissing("404")

    monkeypatch.setattr(hls, "download_hls_parallel", lost)
    with pytest.raises(ProviderUnavailable, match="part of the video"):
        common._download_full_stream_parallel(
            "https://h/i.m3u8", tmp_path / "x.mkv", {}, {}, "copy", "x", "deu"
        )


def test_the_length_of_a_playlist(monkeypatch):
    text = PLAYLIST.format("#EXTINF:4.5,\na.ts\n#EXTINF:3,x\nb.ts\n")
    monkeypatch.setattr(hls, "_fetch_text", lambda url, headers: text)
    assert hls.playlist_seconds("https://h/i.m3u8", {}) == 7.5
    text = text.replace("#EXT-X-ENDLIST\n", "")
    assert hls.playlist_seconds("https://h/i.m3u8", {}) is None


def _video(path, seconds, *more):
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y", "-f", "lavfi"),
            *("-i", f"testsrc=s=64x64:r=10:d={seconds}"),
            *("-f", "lavfi", "-i", f"sine=d={seconds}"),
            *("-c:v", "mpeg4", "-g", "10", "-c:a", "aac", *more, str(path)),
        ],
        check=True,
    )


@needs_ffmpeg
@pytest.mark.parametrize("lost", [set(), {5, 6}, {13, 14}])
def test_a_file_with_a_hole_or_a_missing_end_is_refused(tmp_path, monkeypatch, lost):
    whole = tmp_path / "whole.mkv"
    _video(whole, 60)
    parts = []
    for n in range(15):
        if n in lost:
            continue
        part = tmp_path / f"{n}.ts"
        subprocess.run(
            [
                *("ffmpeg", "-v", "error", "-y", "-ss", str(n * 4), "-t", "4"),
                *("-i", str(whole), "-c", "copy", "-output_ts_offset", str(n * 4)),
                str(part),
            ],
            check=True,
        )
        parts.append(part.read_bytes())
    joined = tmp_path / "joined.ts"
    joined.write_bytes(b"".join(parts))
    monkeypatch.setattr(hls, "playlist_seconds", lambda url, headers: 60.0)
    if not lost:
        common._refuse_holes("https://h/i.m3u8?t=1", {}, joined)
        return
    with pytest.raises(ProviderUnavailable, match="part of the video"):
        common._refuse_holes("https://h/i.m3u8?t=1", {}, joined)
    common._refuse_holes("https://h/film.mp4", {}, joined)  # not a playlist


def test_sound_that_ends_early_is_not_added(monkeypatch):
    lengths = {"video": 1200.0, "sound": 300.0}
    monkeypatch.setattr(common, "_media_time", lambda path, what: lengths[path])
    fit = common.align.Fit(True, 0.0)
    monkeypatch.setattr(common.align, "measure", lambda *a: fit)
    with pytest.raises(ProviderUnavailable, match="ends early"):
        common._fitted_audio("video", "sound", 0.0)


def test_a_mirror_keeps_the_file_name_of_the_page_it_stands_in_for():
    episode = SimpleNamespace(_mirror_source_url="u", _x__episode_path="/a")
    before = dict(vars(episode))
    common._reset_naming_cache(episode)
    assert vars(episode) == before


# --- a library that is away --------------------------------------------------
def test_an_empty_mount_point_counts_as_away(monkeypatch, tmp_path):
    root = tmp_path / "nas"
    root.mkdir()
    rows = [{"folder": "Show", "where": "NAS / german-dub"}, {"where": "Other"}]
    report = {"finished_at": datetime.now(UTC).isoformat(), "results": rows}
    monkeypatch.setitem(completeness._state, "report", report)
    os.utime(root, (1e9, 1e9))
    assert completeness._is_away("NAS", root)
    assert completeness._is_away("New", root / "none")
    assert not completeness._is_away("New", root)
    show = root / "Show"
    show.mkdir()
    assert not completeness._is_away("NAS", root)
    show.rmdir()
    os.utime(root, (4e9, 4e9))  # cleared by hand after the last check
    assert not completeness._is_away("NAS", root)


def test_a_library_that_is_away_still_holds_its_episodes():
    url = "https://aniworld.to/anime/stream/show"
    here = {
        "folder": "Show",
        "where": "A",
        "status": "incomplete",
        "series_url": url,
        "missing_episodes": ["e1"],
        "missing": 1,
    }
    away = {
        "folder": "Show",
        "where": "B",
        "status": "complete",
        "series_url": url,
        "missing_episodes": [],
        "unavailable": True,
    }
    completeness.link_libraries([here, away])
    assert here["elsewhere"] == {"e1": "B"} and here["status"] == "complete"


def test_a_folder_that_cannot_be_read_is_not_empty(monkeypatch, tmp_path):
    (tmp_path / "Show - S01E01.mkv").write_bytes(b"x")
    assert set(media.episode_files_in_folder(tmp_path, strict=True)) == {(1, 1)}

    def walk(folder, onerror=None):
        onerror(PermissionError("no"))
        return iter(())

    monkeypatch.setattr(media.os, "walk", walk)
    assert media.episode_files_in_folder(tmp_path) == {}
    with pytest.raises(OSError):
        media.episode_files_in_folder(tmp_path, strict=True)


def test_the_disk_guard_does_not_create_a_lost_library(monkeypatch, tmp_path):
    root = tmp_path / "nas"
    monkeypatch.setattr(paths, "download_roots", lambda: [("NAS", 1, root)])
    monkeypatch.setattr(history, "last_saved", lambda folder: None)
    assert disk_guard._lost_root(root / "german-dub") is None  # brand new
    monkeypatch.setattr(history, "last_saved", {root: 2e9}.get)
    assert disk_guard._lost_root(root / "german-dub") == root
    assert "not reachable" in disk_guard.check(root / "german-dub")
    root.mkdir()  # only the empty mount point is left
    os.utime(root, (1e9, 1e9))
    assert disk_guard._lost_root(root / "german-dub") == root
    os.utime(root, (3e9, 3e9))  # emptied by hand after the last download
    assert disk_guard._lost_root(root / "german-dub") is None
    os.utime(root, (1e9, 1e9))
    (root / "Show").mkdir()
    os.utime(root, (1e9, 1e9))
    assert disk_guard._lost_root(root / "german-dub") is None


def test_which_folders_were_used(tmp_path):
    item = {"id": 1, "title": "Show", "language": "German Dub", "provider": "VOE"}
    file = tmp_path / "nas" / "Show" / "a.mkv"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"x")
    history.record(queue_id=1, item=item, episode_url="u", status="ok", path=file)
    assert abs(history.last_saved(tmp_path / "nas") - time.time()) < 60
    assert history.last_saved(tmp_path / "na") is None


# --- files set aside -------------------------------------------------------------
@pytest.mark.parametrize("ending", [".upgrade", ".defekt"])
def test_a_file_set_aside_cannot_be_deleted_as_an_episode(
    monkeypatch, tmp_path, ending
):
    monkeypatch.setattr(library, "_resolve_base", lambda *args: tmp_path)
    kept = tmp_path / "Show" / f"Show S01E001.mkv{ending}"
    kept.parent.mkdir()
    kept.write_bytes(b"x")
    for file_path in (None, kept.name):
        with pytest.raises(library.LibraryError):
            library.delete("Show", season=1, episode=1, file_path=file_path)
    assert kept.exists()


def test_the_old_file_of_a_finished_swap_is_cleared_later(tmp_path):
    new = tmp_path / "Film.mkv"
    new.write_bytes(b"new")
    old = tmp_path / f"Film.mkv{upgrades.UPGRADE_SUFFIX}"
    old.write_bytes(b"old")
    entry = upgrades._upsert("quality", new, title="Film", source_url="u", label="CAM")
    upgrades._update(entry, status="done", backup=str(old))
    assert upgrades.pending()
    new.rename(tmp_path / "away")
    upgrades.settle_swaps()
    assert old.exists()  # without the new file it is the only one
    (tmp_path / "away").rename(new)
    upgrades.settle_swaps()
    assert not old.exists() and new.exists() and not upgrades.pending()


def test_ignoring_a_film_during_its_check_lasts(monkeypatch, tmp_path):
    film = tmp_path / "Film.mkv"
    film.write_bytes(b"x")
    page = "https://megakino.x/1.html"
    entry = upgrades._upsert("quality", film, title="F", source_url=page, label="CAM")

    def look(url):
        upgrades.dismiss(entry)
        return "HD"

    monkeypatch.setattr(upgrades, "_quality_label", look)
    monkeypatch.setattr(completeness, "_pace", lambda *a: None)
    before = None
    upgrades.check_films()
    before = upgrades.get(entry)["status"]
    assert before not in ("watching", "available", "queued")


# --- the queue, the schedule, the watch list -------------------------------------
def test_an_item_left_running_does_not_block_the_queue():
    first = db.add_to_queue("A", "u", ["http://x/1"], "German Dub", "VOE")
    db.set_queue_status(first, "running")
    assert worker._claim_next() is None
    worker._free_stuck()
    assert worker._claim_next()["id"] == first


def test_autosync_runs_once_when_the_clocks_go_back(monkeypatch):
    zone = pytest.importorskip("zoneinfo").ZoneInfo("Europe/Berlin")
    monkeypatch.setattr(
        autosync,
        "_local",
        lambda when: when.astimezone(zone).replace(tzinfo=None),
    )
    monkeypatch.setattr(
        autosync, "_utc", lambda when: when.replace(tzinfo=zone).astimezone(UTC)
    )
    monkeypatch.setattr(autosync, "autosync_enabled", lambda: True)
    monkeypatch.setattr(
        autosync, "autosync_cron_schedule", lambda: schedule.parse("*/15 * * * *")
    )
    last = datetime(2026, 10, 25, 1, 10, tzinfo=UTC)
    monkeypatch.setattr(autosync, "_now", lambda: last)
    db.set_autosync_state(last_run=last.isoformat())
    assert autosync.next_run_at() > last


def test_an_episode_found_on_disk_counts_as_downloaded(tmp_path):
    item = {"id": 1, "title": "Show", "language": "German Dub", "provider": "VOE"}
    show = "https://aniworld.to/anime/stream/show"
    page = f"{show}/staffel-1/episode-1"
    item["series_url"] = show
    history.record(queue_id=1, item=item, episode_url=page, status="present")
    assert page in watchlist._downloaded_urls(show, "German Dub")


# --- damaged files and switched off sites ------------------------------------------
def test_a_damaged_file_is_not_a_storage_failure(monkeypatch, tmp_path):
    file = tmp_path / "a.mkv"
    file.write_bytes(b"x" * 200)
    answer = (None, False, False, "a.mkv: Input/output error")
    monkeypatch.setattr(filehealth, "_run_probe", lambda path: answer)
    assert filehealth.probe(file, fresh=True)["error"] == "damaged"
    monkeypatch.setattr(filehealth, "_storage_reads", lambda *a: False)
    assert filehealth.is_io_error(filehealth.probe(file, fresh=True)["error"])


def test_every_site_can_be_told_from_its_pages(monkeypatch):
    from aniworld_plus.providers import PROVIDERS

    asked = []
    monkeypatch.setattr(
        settings_store, "site_enabled", lambda key: asked.append(key) or False
    )
    for provider in PROVIDERS:
        key = settings_store._PROVIDER_KEYS.get(provider.name, provider.name.lower())
        assert key in settings_store.SITE_KEYS or provider.name == "HentaiHaven", key
    assert not settings_store.url_enabled("https://aniworld.to/anime/stream/show")
    assert settings_store.url_enabled("https://example.com/")


# --- found by the second audit ---------------------------------------------------
@needs_ffmpeg
def test_a_hole_in_the_sound_alone_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(hls, "playlist_seconds", lambda url, headers: 30.0)
    whole, hole = tmp_path / "whole.mka", tmp_path / "hole.mka"
    _video(whole, 30, "-vn")
    common._refuse_holes("https://h/i.m3u8", {}, whole)
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y", "-i", str(whole), "-c", "copy"),
            *("-bsf:a", "noise=drop='between(n,430,780)'", str(hole)),
        ],
        check=True,
    )
    with pytest.raises(ProviderUnavailable, match="no sound"):
        common._refuse_holes("https://h/i.m3u8", {}, hole)


def test_a_mirror_download_knows_its_renamed_file(monkeypatch, tmp_path):
    from aniworld_plus.models.common import naming

    old, new = tmp_path / "Show unknown.mkv", tmp_path / "Show 1080p.mkv"
    old.write_bytes(b"x")

    class Twin:
        season_episode_number = episode_number = 1
        _mirror_source_url = "https://s.to/serie/show/staffel-1/episode-1"
        _resolution = "unknown"

        def __init__(self):
            self.__episode_path = old

        @property
        def _episode_path(self):
            return self.__episode_path

    monkeypatch.setenv("ANIWORLD_NAMING_TEMPLATE", "{title} {resolution}")
    monkeypatch.setattr(common, "_read_container_resolution", lambda path: "1080p")
    monkeypatch.setattr(
        naming,
        "numbered_episode_path",
        lambda ep, *a, **k: (tmp_path, tmp_path / f"Show {ep._resolution}.mkv"),
    )
    twin = Twin()
    common._finalize_resolution_naming(twin)
    assert new.exists() and twin._episode_path == new


@pytest.mark.parametrize("unread", [False, True])
def test_a_site_that_is_down_is_not_a_missing_library(monkeypatch, tmp_path, unread):
    show = tmp_path / "Show"
    show.mkdir()
    old = {"folder": "Show", "where": "", "status": "incomplete", "missing": 1}
    fresh = {"folder": "Show", "where": "", "status": "error", "reason": "down"}
    if unread:
        fresh["unread"] = True
    monkeypatch.setitem(completeness._state, "report", {"results": [old]})
    monkeypatch.setattr(completeness, "_save_report", lambda report: None)
    monkeypatch.setattr(paths, "download_roots", lambda: [("L", 1, tmp_path)])
    monkeypatch.setattr(
        completeness, "_title_folders", lambda roots=None: [(show, "", 1)]
    )
    monkeypatch.setattr(completeness, "_check_folder", lambda *a, **k: dict(fresh))
    row = completeness.run_check()["results"][0]
    assert (row["status"], bool(row.get("unavailable"))) == (
        ("incomplete", True) if unread else ("error", False)
    )


def test_a_checked_address_is_the_one_connected_to(monkeypatch):
    from aniworld_plus.models.common import http

    monkeypatch.setattr(http, "getproxies", dict)
    with http._pinned_session("megakino.example", ["203.0.113.7"]) as session:
        found = session.resolver.getaddrinfo(
            "megakino.example", 443, socket.AF_INET, socket.SOCK_STREAM
        )
    assert {info[4][0] for info in found} == {"203.0.113.7"}


def test_only_admins_read_where_the_libraries_lie(app, monkeypatch, tmp_path):
    from aniworld_plus.web.views import api_queue

    root = tmp_path / "pool" / "Anime"
    monkeypatch.setattr(paths, "download_roots", lambda: [("Anime", 1, root)])
    error = f"cannot write {root / 'Show'}, no room in {root.parent}"
    for admin in (True, False):
        monkeypatch.setattr(api_queue, "_is_admin", lambda admin=admin: admin)
        items = [{"errors": json.dumps([{"error": error}])}, {"errors": None}]
        api_queue._hide_folders(items)
        text = json.loads(items[0]["errors"])[0]["error"]
        if admin:
            assert text == error
        else:
            assert str(tmp_path) not in text and "Anime" in text
