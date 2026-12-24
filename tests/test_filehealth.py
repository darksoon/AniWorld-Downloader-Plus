"""Broken and duplicate episode files (library check)."""

import pytest

from aniworld_plus.web import completeness, filehealth


@pytest.fixture
def probes(monkeypatch):
    """Probe results by file name instead of running ffprobe."""
    table = {}

    def fake_probe(path, cached_only=False, fresh=False):
        return table[path.name]

    monkeypatch.setattr(filehealth, "probe", fake_probe)
    monkeypatch.setattr(filehealth, "available", lambda: True)
    return table


def ok(minutes):
    return {"duration": minutes * 60.0, "has_video": 1, "has_audio": 1, "error": None}


def files(tmp_path, *names):
    out = {}
    for name in names:
        path = tmp_path / name
        path.write_bytes(b"x")
        season, episode = int(name[1:3]), int(name[4:6])
        out.setdefault((season, episode), []).append(path)
    return out


def test_a_cut_off_episode_is_reported(tmp_path, probes):
    found = files(tmp_path, "S01E01.mkv", "S01E02.mkv", "S01E03.mkv", "S01E04.mkv")
    probes.update({"S01E01.mkv": ok(24), "S01E02.mkv": ok(24), "S01E03.mkv": ok(23)})
    probes["S01E04.mkv"] = ok(9)
    problems = filehealth.folder_problems(tmp_path, found)
    assert [(p["kind"], p["episode"], p["reason"]) for p in problems] == [
        ("broken", "S01E04", "short")
    ]


def test_short_seasons_and_specials_are_left_alone(tmp_path, probes):
    found = files(
        tmp_path, "S01E01.mkv", "S01E02.mkv", "S01E03.mkv", "S01E04.mkv", "S00E01.mkv"
    )
    for name in ("S01E01.mkv", "S01E02.mkv", "S01E03.mkv"):
        probes[name] = ok(3)  # a series of shorts
    probes["S01E04.mkv"] = ok(1)
    probes["S00E01.mkv"] = ok(1)
    assert filehealth.folder_problems(tmp_path, found) == []


def test_too_few_peers_never_call_a_file_short(tmp_path, probes):
    found = files(tmp_path, "S01E01.mkv", "S01E02.mkv")
    probes.update({"S01E01.mkv": ok(24), "S01E02.mkv": ok(5)})
    assert filehealth.folder_problems(tmp_path, found) == []


@pytest.mark.parametrize(
    "result, reason",
    [
        (
            {
                "duration": None,
                "has_video": 0,
                "has_audio": 0,
                "error": "moov atom not found",
            },
            "unreadable",
        ),
        (
            {"duration": 1400.0, "has_video": 1, "has_audio": 0, "error": None},
            "no-audio",
        ),
        (
            {"duration": 1400.0, "has_video": 0, "has_audio": 1, "error": None},
            "no-video",
        ),
    ],
)
def test_unreadable_and_silent_files_are_reported(tmp_path, probes, result, reason):
    found = files(tmp_path, "S01E01.mkv")
    probes["S01E01.mkv"] = result
    (problem,) = filehealth.folder_problems(tmp_path, found)
    assert problem["reason"] == reason


def test_two_files_for_one_episode_are_a_duplicate(tmp_path, probes):
    found = files(tmp_path, "S01E01.mkv")
    other = tmp_path / "Show S01E01 WEB.mp4"
    other.write_bytes(b"xx")
    found[(1, 1)].append(other)
    probes.update({"S01E01.mkv": ok(24), "Show S01E01 WEB.mp4": ok(24)})
    (problem,) = filehealth.folder_problems(tmp_path, found)
    assert problem["kind"] == "duplicate"
    assert {f["file"] for f in problem["files"]} == {
        "S01E01.mkv",
        "Show S01E01 WEB.mp4",
    }
    assert filehealth.reported_files([problem]) == {"S01E01.mkv", "Show S01E01 WEB.mp4"}


def test_probe_results_are_cached_by_size_and_mtime(tmp_path, monkeypatch):
    from aniworld_plus.web import db

    calls = []
    monkeypatch.setattr(
        filehealth,
        "_run_probe",
        lambda path: calls.append(path) or (1400.0, True, True, None),
    )
    store = {}
    monkeypatch.setattr(
        db,
        "file_health_cached",
        lambda p, size, mtime: store.get((str(p), size, mtime)),
    )
    monkeypatch.setattr(
        db,
        "file_health_store",
        lambda p, size, mtime, d, v, a, e: store.__setitem__(
            (str(p), size, mtime),
            {"duration": d, "has_video": int(v), "has_audio": int(a), "error": e},
        ),
    )
    path = tmp_path / "S01E01.mkv"
    path.write_bytes(b"abc")
    filehealth.probe(path)
    filehealth.probe(path)
    assert len(calls) == 1
    path.write_bytes(b"abcd")  # changed file: probed again
    filehealth.probe(path)
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# Deleting a reported file
# ---------------------------------------------------------------------------
@pytest.fixture
def reported(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    show = root / "Show"
    (show / "Season 1").mkdir(parents=True)
    bad = show / "Season 1" / "Show S01E04.mkv"
    bad.write_bytes(b"x")
    (show / "Season 1" / "Show S01E04.nfo").write_text("nfo")
    good = show / "Season 1" / "Show S01E05.mkv"
    good.write_bytes(b"x")
    info = bad.stat()
    report = {
        "results": [
            {
                "folder": "Show",
                "where": "Anime",
                "problems": [
                    {
                        "kind": "broken",
                        "episode": "S01E04",
                        "file": "Season 1/Show S01E04.mkv",
                        "reason": "unreadable",
                        "size": info.st_size,
                        "mtime": info.st_mtime,
                    }
                ],
            }
        ]
    }
    monkeypatch.setitem(completeness._state, "report", report)
    monkeypatch.setitem(completeness._state, "running", False)
    monkeypatch.setattr(
        completeness.paths, "download_roots", lambda: [("Anime", 1, root)]
    )
    monkeypatch.setattr(completeness.paths, "lang_separation_enabled", lambda: False)
    monkeypatch.setattr(completeness, "_refresh_row", lambda name, where=None: None)
    monkeypatch.setattr(filehealth, "still_broken", lambda path: True)
    monkeypatch.setattr(completeness.db, "file_health_forget", lambda path: None)
    monkeypatch.setattr(completeness, "_save_report", lambda report: None)
    return show


def test_a_reported_file_and_its_sidecar_are_deleted(reported):
    completeness.delete_reported_file("Show", "Anime", "Season 1/Show S01E04.mkv")
    assert not (reported / "Season 1" / "Show S01E04.mkv").exists()
    assert not (reported / "Season 1" / "Show S01E04.nfo").exists()
    assert (reported / "Season 1" / "Show S01E05.mkv").exists()


@pytest.mark.parametrize(
    "name",
    ["Season 1/Show S01E05.mkv", "../Show/Season 1/Show S01E05.mkv", "/etc/passwd"],
)
def test_only_reported_files_can_be_deleted(reported, name):
    with pytest.raises(LookupError):
        completeness.delete_reported_file("Show", "Anime", name)
    assert (reported / "Season 1" / "Show S01E05.mkv").exists()


def test_delete_endpoint_refuses_unreported_files(client, reported):
    res = client.post(
        "/api/library/file/delete",
        json={"folder": "Show", "where": "Anime", "file": "Season 1/Show S01E05.mkv"},
    )
    assert res.status_code == 404
    assert (reported / "Season 1" / "Show S01E05.mkv").exists()


def test_unknown_probe_results_are_never_broken(tmp_path, probes):
    found = files(tmp_path, "S01E01.mkv", "S01E02.mkv")
    probes["S01E01.mkv"] = {
        "duration": None,
        "has_video": 0,
        "has_audio": 0,
        "error": "ffprobe missing",
    }
    probes["S01E02.mkv"] = {
        "duration": None,
        "has_video": 0,
        "has_audio": 0,
        "error": "probe timed out",
    }
    assert filehealth.folder_problems(tmp_path, found) == []


def test_no_ffprobe_means_no_file_check(tmp_path, probes, monkeypatch):
    monkeypatch.setattr(filehealth, "available", lambda: False)
    found = files(tmp_path, "S01E01.mkv")
    probes["S01E01.mkv"] = {
        "duration": None,
        "has_video": 0,
        "has_audio": 0,
        "error": "bad",
    }
    assert filehealth.folder_problems(tmp_path, found) == []


def test_a_missing_length_is_not_called_short(tmp_path, probes):
    found = files(tmp_path, "S01E01.mkv", "S01E02.mkv", "S01E03.mkv", "S01E04.mkv")
    probes.update({"S01E01.mkv": ok(24), "S01E02.mkv": ok(24), "S01E03.mkv": ok(24)})
    probes["S01E04.mkv"] = {
        "duration": None,
        "has_video": 1,
        "has_audio": 1,
        "error": None,
    }
    assert filehealth.folder_problems(tmp_path, found) == []


def test_parts_and_different_lengths_are_not_duplicates(tmp_path, probes):
    found = {}
    for name in ("Show S01E01 Part 1.mkv", "Show S01E01 Part 2.mkv"):
        (tmp_path / name).write_bytes(b"x")
        found.setdefault((1, 1), []).append(tmp_path / name)
    for name in ("Show S01E02.mkv", "Show S01E02 extended.mkv"):
        (tmp_path / name).write_bytes(b"x")
        found.setdefault((1, 2), []).append(tmp_path / name)
    probes.update(
        {
            "Show S01E01 Part 1.mkv": ok(24),
            "Show S01E01 Part 2.mkv": ok(24),
            "Show S01E02.mkv": ok(24),
            "Show S01E02 extended.mkv": ok(48),
        }
    )
    assert filehealth.folder_problems(tmp_path, found) == []


def test_read_errors_are_not_cached(tmp_path, monkeypatch):
    from aniworld_plus.web import db

    monkeypatch.setattr(
        filehealth, "_run_probe", lambda path: (None, False, False, "I/O error")
    )
    stored = []
    monkeypatch.setattr(db, "file_health_cached", lambda p, size, mtime: None)
    monkeypatch.setattr(db, "file_health_store", lambda *args: stored.append(args))
    path = tmp_path / "S01E01.mkv"
    path.write_bytes(b"abc")
    filehealth.probe(path)
    assert stored == []


def test_a_file_replaced_since_the_check_is_not_deleted(reported):
    bad = reported / "Season 1" / "Show S01E04.mkv"
    bad.write_bytes(b"a new, good download")
    with pytest.raises(completeness.StaleReport):
        completeness.delete_reported_file("Show", "Anime", "Season 1/Show S01E04.mkv")
    assert bad.exists()


def test_a_file_that_reads_fine_now_is_not_deleted(reported, monkeypatch):
    monkeypatch.setattr(filehealth, "still_broken", lambda path: False)
    with pytest.raises(completeness.StaleReport):
        completeness.delete_reported_file("Show", "Anime", "Season 1/Show S01E04.mkv")
    assert (reported / "Season 1" / "Show S01E04.mkv").exists()


def _entry(path):
    info = path.stat()
    return {
        "file": f"Season 1/{path.name}",
        "size": info.st_size,
        "mtime": info.st_mtime,
    }


def test_the_last_copy_of_a_duplicate_stays(reported, monkeypatch):
    season = reported / "Season 1"
    a, b = season / "Show S01E05.mkv", season / "Show S01E05.mp4"
    b.write_bytes(b"y")
    (season / "Show S01E05.nfo").write_text("nfo")
    completeness._state["report"]["results"][0]["problems"] = [
        {"kind": "duplicate", "episode": "S01E05", "files": [_entry(a), _entry(b)]}
    ]
    probed = {"error": "unreadable"}
    monkeypatch.setattr(filehealth, "probe", lambda *a, **k: probed)
    with pytest.raises(completeness.StaleReport):  # the other one is broken
        completeness.delete_reported_file("Show", "Anime", "Season 1/Show S01E05.mp4")
    assert b.exists()
    probed = {"has_video": True, "has_audio": True, "duration": 1400}
    completeness.delete_reported_file("Show", "Anime", "Season 1/Show S01E05.mp4")
    assert not b.exists()
    assert (season / "Show S01E05.nfo").exists()  # still belongs to the .mkv
    with pytest.raises(completeness.StaleReport):
        completeness.delete_reported_file("Show", "Anime", "Season 1/Show S01E05.mkv")
    assert a.exists()


def test_a_report_entry_pointing_outside_is_refused(reported, tmp_path):
    outside = tmp_path / "outside.mkv"
    outside.write_bytes(b"x")
    info = outside.stat()
    completeness._state["report"]["results"][0]["problems"] = [
        {
            "kind": "broken",
            "episode": "S01E01",
            "file": "../../outside.mkv",
            "reason": "unreadable",
            "size": info.st_size,
            "mtime": info.st_mtime,
        }
    ]
    with pytest.raises(LookupError):
        completeness.delete_reported_file("Show", "Anime", "../../outside.mkv")
    assert outside.exists()


def test_delete_endpoint_deletes_a_reported_file(client, reported):
    res = client.post(
        "/api/library/file/delete",
        json={"folder": "Show", "where": "Anime", "file": "Season 1/Show S01E04.mkv"},
    )
    assert res.status_code == 200
    assert not (reported / "Season 1" / "Show S01E04.mkv").exists()


# ---------------------------------------------------------------------------
# Failed downloads that are on disk by now
# ---------------------------------------------------------------------------
def _queue_row(monkeypatch, items):
    settled = []
    monkeypatch.setattr(completeness.db, "queue_items_with_errors", lambda: items)
    monkeypatch.setattr(completeness.db, "settle_queue_item", settled.append)
    return settled


def test_a_failed_episode_fetched_later_settles_the_queue_row(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    season = root / "Clevatess" / "Season 2"
    season.mkdir(parents=True)
    (season / "Clevatess S02E04.mkv").write_bytes(b"x")
    monkeypatch.setattr(
        completeness.paths, "download_roots", lambda: [("Anime", 1, root)]
    )
    monkeypatch.setattr(completeness.paths, "lang_separation_enabled", lambda: False)
    url = "https://aniworld.to/anime/stream/clevatess"
    settled = _queue_row(
        monkeypatch,
        [
            {
                "id": 25,
                "series_url": url,
                "errors": f'[{{"url": "{url}/staffel-2/episode-4"}}]',
            },
            {
                "id": 26,
                "series_url": url,
                "errors": f'[{{"url": "{url}/staffel-2/episode-5"}}]',
            },
            {
                "id": 27,
                "series_url": url,
                "errors": f'[{{"url": "{url}/filme/film-1"}}]',
            },
        ],
    )
    rows = [{"folder": "Clevatess", "where": "Anime", "series_url": url}]
    assert completeness.settle_finished_queue(rows) == [25]
    assert settled == [25]
