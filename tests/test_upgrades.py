"""Upgrade watch: films below HD wait for the HD copy, swaps never lose a file."""

from pathlib import Path

import pytest

from aniworld_plus.web import db, upgrades

FILM = "https://megakino33.com/films/1-some-film.html"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    db.init_db()
    monkeypatch.setattr(upgrades, "_push", lambda *texts: None)
    monkeypatch.setattr("aniworld_plus.web.completeness._pace", lambda *a: None)


@pytest.mark.parametrize(
    ("label", "rank"),
    [
        ("CAM", 0),
        ("HD-CAM", 0),
        ("TS/LINE", 1),
        ("HDTS", 1),
        ("DVDSCR", 2),
        ("HD", 3),
        ("WEB-DL 1080p", 3),
        ("BluRay", 3),
        ("", None),
        ("Neu", None),
        # megakino, live: picture/sound
        ("HD/MD", 2),
        ("HD/LD", 2),
        ("HD/LINE", 2),
        ("TS/MD", 1),
        ("TS/MIC", 1),
        ("CAM/MD", 0),
        ("HD-TS", 1),
        ("HDTC", 1),
        ("TSRip", 1),
        ("1080p CAM", 0),
        ("Webcam", 0),
        ("BDRip", 3),
        ("DVDRip", 3),
        ("HDTV", 3),
        ("FullHD", 3),
        ("Kino", None),
    ],
)
def test_quality_rank(label, rank):
    assert upgrades.quality_rank(label) == rank


class _Episode:
    def __init__(self, label):
        self.quality_label = label


def _item():
    return {
        "title": "Some Film",
        "series_url": FILM,
        "language": "German Dub",
        "provider": "VOE",
        "custom_path_id": None,
    }


def test_only_a_film_below_hd_is_watched(tmp_path):
    film = tmp_path / "Some Film (2026).mkv"
    film.write_bytes(b"x")
    assert upgrades.note_download(_item(), FILM, film, _Episode("HD")) is None
    assert upgrades.note_download(_item(), FILM, film, _Episode(None)) is None
    entry_id = upgrades.note_download(_item(), FILM, film, _Episode("TS/LINE"))
    entry = upgrades.get(entry_id)
    assert entry["status"] == "watching" and entry["label"] == "TS/LINE"


def _watched(tmp_path, label="TS/LINE"):
    folder = tmp_path / "Some Film (2026)"
    folder.mkdir()
    film = folder / "Some Film (2026).mkv"
    film.write_bytes(b"old")
    entry_id = upgrades.note_download(_item(), FILM, film, _Episode(label))
    return entry_id, film


def test_an_hd_copy_makes_the_film_available(tmp_path, monkeypatch):
    entry_id, _film = _watched(tmp_path)
    monkeypatch.setattr(upgrades, "_quality_label", lambda url: "TS/LINE")
    assert upgrades.check_films() == []
    assert upgrades.get(entry_id)["status"] == "watching"
    monkeypatch.setattr(upgrades, "_quality_label", lambda url: "HD")
    better = upgrades.check_films()
    assert [b["id"] for b in better] == [entry_id]
    entry = upgrades.get(entry_id)
    assert entry["status"] == "available" and entry["new_label"] == "HD"


GOOD = {"duration": 6000.0, "has_video": 1, "has_audio": 1, "error": None}


def _probes(monkeypatch, table):
    """table: function path -> probe dict."""
    monkeypatch.setattr("aniworld_plus.web.filehealth.available", lambda: True)
    monkeypatch.setattr(upgrades, "_probe", lambda path: table(Path(path)))


def _swap(tmp_path, monkeypatch, table=lambda p: GOOD):
    entry_id, film = _watched(tmp_path)
    upgrades._update(entry_id, status="available", new_label="HD")
    _probes(monkeypatch, table)
    queue_id = upgrades.start_swap(entry_id)
    item = db.get_queue_item(queue_id)
    assert item["source"] == "upgrade"
    backup = film.with_name(film.name + upgrades.UPGRADE_SUFFIX)
    assert film.exists() and not backup.exists(), "in place until the download starts"
    upgrades.begin(item, FILM)
    assert backup.exists() and not film.exists()
    return entry_id, film, backup, queue_id


def _finish(queue_id, written=None):
    from aniworld_plus.web import history

    item = db.get_queue_item(queue_id)
    if written is not None:
        history.record(
            queue_id=queue_id, item=item, episode_url=FILM, status="ok", path=written
        )
    with db.session() as conn:
        conn.execute(
            "UPDATE download_queue SET status = 'completed' WHERE id = ?", (queue_id,)
        )


def test_a_good_new_copy_replaces_the_old_one(tmp_path, monkeypatch):
    entry_id, film, backup, queue_id = _swap(tmp_path, monkeypatch)
    assert upgrades.settle_swaps() == (0, 0)  # still in the queue
    film.write_bytes(b"new and better")
    _finish(queue_id, film)
    assert upgrades.settle_swaps() == (1, 0)
    assert film.read_bytes() == b"new and better" and not backup.exists()
    entry = upgrades.get(entry_id)
    assert entry["status"] == "done" and entry["label"] == "HD"


def test_a_short_new_copy_brings_the_old_one_back(tmp_path, monkeypatch):
    def table(path):
        if path.read_bytes() == b"old":
            return GOOD
        return {**GOOD, "duration": 60.0}

    entry_id, film, backup, queue_id = _swap(tmp_path, monkeypatch, table)
    film.write_bytes(b"cut")
    _finish(queue_id, film)
    assert upgrades.settle_swaps() == (0, 1)
    assert film.read_bytes() == b"old" and not backup.exists()
    assert upgrades.get(entry_id)["status"] == "failed"


def test_a_failed_download_brings_the_old_one_back(tmp_path, monkeypatch):
    entry_id, film, _backup, queue_id = _swap(tmp_path, monkeypatch)
    _finish(queue_id)
    assert upgrades.settle_swaps() == (0, 1)
    assert film.read_bytes() == b"old"
    assert upgrades.get(entry_id)["status"] == "failed"


def test_a_file_the_download_did_not_write_never_counts(tmp_path, monkeypatch):
    _entry_id, film, _backup, queue_id = _swap(tmp_path, monkeypatch)
    other = film.with_name("Another Film (2026).mkv")
    other.write_bytes(b"another film, just as long")
    _finish(queue_id)
    assert upgrades.settle_swaps() == (0, 1)
    assert film.read_bytes() == b"old" and other.exists()


def test_a_failed_probe_decides_nothing(tmp_path, monkeypatch):
    entry_id, film, backup, queue_id = _swap(tmp_path, monkeypatch)
    film.write_bytes(b"new")
    _finish(queue_id, film)
    hiccup = {"duration": None, "has_video": 0, "has_audio": 0, "error": "probe failed"}
    _probes(monkeypatch, lambda path: hiccup)
    assert upgrades.settle_swaps() == (0, 0)
    assert backup.exists() and film.exists()
    assert upgrades.get(entry_id)["status"] == "queued"
    _probes(monkeypatch, lambda path: GOOD)
    assert upgrades.settle_swaps() == (1, 0)


def test_a_new_file_without_sound_is_no_upgrade(tmp_path, monkeypatch):
    def table(path):
        if path.read_bytes() == b"old":
            return GOOD
        return {**GOOD, "has_audio": 0}

    _entry_id, film, _backup, queue_id = _swap(tmp_path, monkeypatch, table)
    film.write_bytes(b"silent")
    _finish(queue_id, film)
    assert upgrades.settle_swaps() == (0, 1)
    assert film.read_bytes() == b"old"


def test_no_swap_without_a_readable_old_file(tmp_path, monkeypatch):
    entry_id, film = _watched(tmp_path)
    upgrades._update(entry_id, status="available", new_label="HD")
    _probes(
        monkeypatch, lambda path: {**GOOD, "error": "probe failed", "duration": None}
    )
    with pytest.raises(LookupError):
        upgrades.start_swap(entry_id)
    assert film.exists() and upgrades.get(entry_id)["status"] == "available"


def test_no_swap_while_only_watching(tmp_path, monkeypatch):
    entry_id, film = _watched(tmp_path)
    _probes(monkeypatch, lambda path: GOOD)
    with pytest.raises(LookupError):
        upgrades.start_swap(entry_id)
    assert film.exists()


def test_a_failed_swap_is_not_armed_again_by_itself(tmp_path, monkeypatch):
    entry_id, film, _backup, queue_id = _swap(tmp_path, monkeypatch)
    _finish(queue_id)
    upgrades.settle_swaps()
    upgrades.note_download(_item(), FILM, film, _Episode("CAM"))
    assert upgrades.get(entry_id)["status"] == "failed"


def test_an_episode_is_never_watched_for_quality(tmp_path):
    episode = _Episode("CAM")
    episode.is_series = True
    path = tmp_path / "Show S01E01.mkv"
    path.write_bytes(b"x")
    assert upgrades.note_download(_item(), FILM, path, episode) is None


def test_a_dismissed_film_is_not_checked(tmp_path, monkeypatch):
    entry_id, _film = _watched(tmp_path)
    upgrades.dismiss(entry_id)
    monkeypatch.setattr(upgrades, "_quality_label", lambda url: "HD")
    assert upgrades.check_films() == []
    # downloading the same file again does not wake it up
    upgrades.note_download(_item(), FILM, _film, _Episode("CAM"))
    assert upgrades.get(entry_id)["status"] == "dismissed"


def test_the_endpoints(client, tmp_path, monkeypatch):
    entry_id, _film = _watched(tmp_path)
    data = client.get("/api/upgrades").get_json()
    assert [e["id"] for e in data["entries"]] == [entry_id]
    assert client.post(f"/api/upgrades/{entry_id}/dismiss").status_code == 200
    assert client.post(f"/api/upgrades/{entry_id}/swap").status_code == 409
    # only swapped entries are cleared, an ignored one is kept
    assert client.delete("/api/upgrades/finished").get_json()["removed"] == 0


def test_the_backfill_reads_each_film_page_once(tmp_path, monkeypatch):
    from aniworld_plus.web import history

    monkeypatch.setattr("aniworld_plus.config.ANIWORLD_CONFIG_DIR", str(tmp_path))
    film = tmp_path / "Old Film (2026).mkv"
    film.write_bytes(b"x")
    queue_id = db.add_to_queue("Old Film", FILM, [FILM], "German Dub", "VOE")
    history.record(
        queue_id=queue_id,
        item={**_item(), "series_url": FILM},
        episode_url=FILM,
        status="ok",
        path=film,
    )
    asked = []
    monkeypatch.setattr(
        upgrades, "_quality_label", lambda url: asked.append(url) or "CAM"
    )
    assert upgrades.backfill_films() == 1
    assert upgrades.backfill_films() == 0
    assert asked == [FILM]


def test_the_library_comes_from_the_file_path(tmp_path, monkeypatch):
    lib = tmp_path / "Filme"
    monkeypatch.setattr(
        "aniworld_plus.web.paths.download_roots",
        lambda: [("Default", None, tmp_path / "dl"), ("Filme", 7, lib)],
    )
    assert upgrades._path_id_for(lib / "A (2026)" / "A (2026).mkv") == (7, lib)
    assert upgrades._path_id_for(tmp_path / "elsewhere.mkv") == (None, None)


def test_a_copy_in_another_library_is_no_replacement(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "aniworld_plus.web.paths.download_roots",
        lambda: [("Default", None, tmp_path / "dl"), ("Filme", 7, tmp_path)],
    )
    _entry_id, film, _backup, queue_id = _swap(tmp_path, monkeypatch)
    assert db.get_queue_item(queue_id)["custom_path_id"] == 7
    stray = tmp_path / "dl" / "Some Film (2026).mkv"
    stray.parent.mkdir()
    stray.write_bytes(b"new")
    _finish(queue_id, stray)
    assert upgrades.settle_swaps() == (0, 1)
    assert film.read_bytes() == b"old"


def test_a_worse_copy_under_another_name_is_removed(tmp_path, monkeypatch):
    def table(path):
        if path.read_bytes() == b"old":
            return GOOD
        return {**GOOD, "duration": 60.0}

    _entry_id, film, _backup, queue_id = _swap(tmp_path, monkeypatch, table)
    other = film.with_name("Some Film (2026) 720p.mkv")
    other.write_bytes(b"cut")
    _finish(queue_id, other)
    assert upgrades.settle_swaps() == (0, 1)
    assert film.read_bytes() == b"old" and not other.exists()


def test_a_film_moved_aside_counts_as_busy_for_autosync(tmp_path, monkeypatch):
    _entry_id, _film, _backup, _queue_id = _swap(tmp_path, monkeypatch)
    assert FILM in upgrades.swapping_urls() or upgrades.swapping_urls()


def test_without_a_queue_id_the_history_is_read_by_url(tmp_path, monkeypatch):
    entry_id, film, _backup, queue_id = _swap(tmp_path, monkeypatch)
    monkeypatch.setattr(upgrades, "QUEUE_GRACE", 0)
    upgrades._update(entry_id, queue_id=None)
    film.write_bytes(b"new and better")
    _finish(queue_id, film)
    assert upgrades.settle_swaps() == (1, 0)


def test_clearing_keeps_failed_and_ignored(tmp_path, monkeypatch):
    entry_id, _film = _watched(tmp_path)
    upgrades.dismiss(entry_id)
    assert upgrades.forget_finished() == 0
    assert upgrades.get(entry_id)["status"] == "dismissed"


def test_a_file_moved_aside_survives_deleting_the_title(tmp_path):
    from aniworld_plus.web import library

    video = tmp_path / "Show S01E01.mkv"
    video.write_bytes(b"x")
    (tmp_path / "Show S01E01.mkv.upgrade").write_bytes(b"old")
    (tmp_path / "Show S01E01.mkv.defekt").write_bytes(b"old")
    (tmp_path / "Show S01E01.de.srt").write_bytes(b"sub")
    names = sorted(f.name for f in library._sidecars(video))
    assert names == ["Show S01E01.de.srt"]


def test_the_api_never_shows_an_unexpected_error_text():
    assert upgrades.public_error(LookupError("The file is gone")) == "The file is gone"
    secret = LookupError("[Errno 13] Permission denied: '/mnt/data/x.mkv'")
    assert upgrades.public_error(secret) == "The action could not be done"


def test_an_available_upgrade_is_not_reset_on_every_scan(tmp_path, monkeypatch):
    film = tmp_path / "F (2026).mkv"
    film.write_bytes(b"x")
    values = {"title": "F", "label": "TS", "source_url": "https://x/f"}
    entry_id = upgrades._upsert(upgrades.KIND_QUALITY, str(film), **values)
    upgrades._update(entry_id, status="available")
    upgrades._upsert(upgrades.KIND_QUALITY, str(film), **values)
    assert upgrades.get(entry_id)["status"] == "available"


def test_an_ignored_film_can_be_taken_back(client, tmp_path):
    film = tmp_path / "Film.mkv"
    entry_id = upgrades._upsert("quality", film, title="Film", source_url="x")
    assert client.post(f"/api/upgrades/{entry_id}/watch").status_code == 409

    upgrades.dismiss(entry_id)
    upgrades._update(entry_id, checked_at="2026-12-23 12:00:00")
    assert client.post(f"/api/upgrades/{entry_id}/watch").status_code == 200
    entry = upgrades.get(entry_id)
    assert entry["status"] == "watching"
    assert entry["checked_at"] is None, "the next check takes it first"


@pytest.mark.parametrize("action", ["retry", "resume"])
def test_retrying_a_failed_swap_moves_the_old_file_aside_again(
    client, tmp_path, monkeypatch, action
):
    from aniworld_plus.web import worker

    entry_id, old, _backup, queue_id = _swap(tmp_path, monkeypatch)
    _finish(queue_id)
    assert upgrades.settle_swaps() == (0, 1)
    assert old.is_file()
    monkeypatch.setattr(worker, "ensure_started", lambda *a, **k: None)

    rules = [
        str(r) for r in client.application.url_map.iter_rules() if "queue_id" in str(r)
    ]
    path = next(r for r in rules if action in r).replace("<int:queue_id>", "%d")
    assert client.post(path % queue_id).status_code == 200

    entry = upgrades.get(entry_id)
    assert entry["status"] == "queued"
    assert entry["queue_id"] and old.exists()
    upgrades.begin(db.get_queue_item(entry["queue_id"]), FILM)
    assert not old.exists()
    items = db.get_queue()
    assert [i["id"] for i in items] == [entry["queue_id"]]


def test_a_swap_never_lands_on_a_file_that_was_there_before(tmp_path):
    import os
    from datetime import UTC, datetime

    other = tmp_path / "Some Film (2026).mkv"
    other.write_bytes(b"english")
    began = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    item = {"source": "upgrade", "created_at": f"{began:%Y-%m-%d %H:%M:%S}"}

    os.utime(other, (began.timestamp() - 60,) * 2)
    assert upgrades.occupied(item, other)
    assert not upgrades.occupied({**item, "source": "manual"}, other)
    os.utime(other, (began.timestamp() + 60,) * 2)
    assert not upgrades.occupied(item, other), "written by an earlier try"
    assert not upgrades.occupied(item, tmp_path / "new.mkv")
    assert not upgrades.occupied(item, None)


def test_a_swap_called_off_before_its_download_leaves_the_film(tmp_path, monkeypatch):
    entry_id, film = _watched(tmp_path)
    upgrades._update(entry_id, status="available", new_label="HD")
    _probes(monkeypatch, lambda p: GOOD)
    queue_id = upgrades.start_swap(entry_id)
    assert upgrades.settle_swaps() == (0, 0)
    db.remove_from_queue(queue_id)
    assert upgrades.settle_swaps() == (0, 1)
    assert film.read_bytes() == b"old"
    assert "called off" in upgrades.get(entry_id)["last_error"]


def test_an_older_failed_try_starts_a_real_swap(tmp_path, monkeypatch):
    entry_id, film, _backup, first = _swap(tmp_path, monkeypatch)
    _finish(first)
    upgrades.settle_swaps()
    second = upgrades.start_swap(entry_id)
    with pytest.raises(LookupError):
        upgrades.retry_swap(first)  # the second try is still waiting
    upgrades.begin(db.get_queue_item(second), FILM)
    _finish(second)
    upgrades.settle_swaps()
    third = upgrades.retry_swap(first)
    assert third and upgrades.get(entry_id)["queue_id"] == third
    assert film.exists()
