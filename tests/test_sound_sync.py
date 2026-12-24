"""Tracks out of time: finding them, moving them, taking it back."""

import json
import os
import shutil
import subprocess
import time

import pytest

from aniworld_plus.models.common import align
from aniworld_plus.web import audio_tags as tags
from aniworld_plus.web import db, paths
from aniworld_plus.web import sound_sync as sync
from aniworld_plus.web.views import ADMIN_ENDPOINTS

OLD = time.time() - 3600


@pytest.fixture(autouse=True)
def _fresh():
    db.init_db()
    with db.session() as conn:
        conn.execute("DROP TABLE IF EXISTS homelab_sound_sync")
        conn.execute("DROP TABLE IF EXISTS homelab_audio_tags")
    sync._stop.clear()
    sync._state.update(phase="", done=0, total=0, last_run=None, note="")


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "Series"
    (root / "Show").mkdir(parents=True)
    monkeypatch.setattr(paths, "scan_bases", lambda: [root])
    monkeypatch.setattr(paths, "download_roots", lambda: [("Series", 7, root)])
    return root


def put(root, name="a.mkv"):
    path = root / "Show" / name
    path.write_bytes(b"video")
    os.utime(path, (OLD, OLD))
    return path


def heard(monkeypatch, tracks, fits):
    monkeypatch.setattr(tags, "_probe", lambda path: (tracks, 1400.0))
    monkeypatch.setattr(align, "available", lambda: True)
    monkeypatch.setattr(align, "measure_tracks", lambda path, track, s: fits[track])


def test_only_what_one_would_notice_is_listed(library, monkeypatch):
    put(library)
    fits = {1: align.Fit(True, 0.05), 2: align.Fit(True, -0.4), 3: align.UNKNOWN}
    heard(monkeypatch, ["deu", "jpn", "eng", "fra"], fits)
    sync._check()
    data = sync.report()
    assert data["titles"][0]["shifts"] == {"eng": (-0.4, -0.4)}
    assert data["titles"][0]["against"] == "deu" and data["unknown"] == 1
    # with one track in doubt nobody can say that the first one is wrong
    assert data["titles"][0]["first"] is False


def test_a_different_cut_is_shown_but_not_moved(library, monkeypatch):
    put(library)
    heard(monkeypatch, ["deu", "eng"], {1: align.Fit(False)})
    sync._check()
    entry = sync.report()["titles"][0]
    assert entry["apart"] == 1 and entry["fixable"] == 0
    assert sync._plan(sync._rows([entry["key"]])[0], False) == {}


def test_unchanged_files_are_compared_once(library, monkeypatch):
    put(library)
    heard(monkeypatch, ["deu", "eng"], {1: align.Fit(True, 0.0)})
    sync._check()
    monkeypatch.setattr(align, "measure_tracks", lambda *a: pytest.fail("again"))
    sync._check()


def test_what_moves():
    def plan(late, first):
        return sync._plan({"late": json.dumps(late)}, first)

    late = {"1": 0.0, "2": 0.3, "3": 0.32}
    assert plan(late, False) == {"2": -0.3, "3": -0.32}
    assert plan(late, True) == pytest.approx({"0": 0.31, "1": 0.31})
    assert plan({"1": 0.3, "2": -0.3}, True) == {}
    assert plan({"1": 0.3, "2": None}, True) == {}
    assert plan({"1": 0.1}, False) == {}


def test_deleted_files_leave_but_an_unmounted_library_stays(library, monkeypatch):
    path = put(library)
    put(library, "b.mkv")
    heard(monkeypatch, ["deu", "eng"], {1: align.Fit(True, 0.5)})
    sync._check()
    path.unlink()
    sync._check()
    assert sync.report()["checked"] == 1
    shutil.rmtree(library / "Show")
    sync._check()
    assert sync.report()["checked"] == 1


needs_tools = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("mkvmerge") and align.available()),
    reason="needs FFmpeg, MKVToolNix and numpy",
)


def _film(path, late):
    """Two languages: the same music, different voices, the second one late."""
    noise = "anoisesrc=d=240:c=pink:r=8000:seed=1"
    voice = "anoisesrc=d=240:c=brown:r=8000:a=0.2:seed={}"
    graph = (
        f"[1]asplit[m][n];[m][2]amix[a];[n][3]amix,adelay={round(late * 1000)}:all=1[b]"
    )
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y"),
            *("-f", "lavfi", "-i", "color=s=64x64:r=5:d=240"),
            *("-f", "lavfi", "-i", noise),
            *("-f", "lavfi", "-i", voice.format(2), "-f", "lavfi"),
            *("-i", voice.format(3), "-filter_complex", graph),
            *("-map", "0", "-map", "[a]", "-map", "[b]", "-c:v", "mpeg4"),
            *("-c:a", "aac", "-metadata:s:a:0", "language=deu"),
            *("-metadata:s:a:1", "language=jpn", str(path)),
        ],
        check=True,
    )
    os.utime(path, (OLD, OLD))


@needs_tools
@pytest.mark.parametrize("first", [False, True])
def test_a_real_file_is_corrected_and_restored(library, first):
    path = library / "Show" / "a.mkv"
    _film(path, 0.5)
    sync._check()
    entry = sync.report()["titles"][0]
    assert entry["shifts"]["jpn"][0] == pytest.approx(0.5, abs=0.03)
    sync._apply({entry["key"]: first})
    data = sync.report()
    assert data["titles"] == [] and data["moved"][0]["files"] == 1
    assert sync._lateness(path, 1, 240) == pytest.approx(0, abs=0.05)
    assert tags._probe(path)[0] == ["deu", "jpn"]
    sync._undo([entry["key"]])
    assert sync._lateness(path, 1, 240) == pytest.approx(0.5, abs=0.05)
    assert sync.report()["moved"] == []
    assert [p.name for p in path.parent.iterdir()] == ["a.mkv"]


@needs_tools
def test_a_copy_that_is_still_off_is_thrown_away(library, monkeypatch):
    path = library / "Show" / "a.mkv"
    _film(path, 0.5)
    sync._check()
    key = sync.report()["titles"][0]["key"]
    before = path.read_bytes()
    monkeypatch.setattr(sync, "_lateness", lambda *a: 0.5)
    sync._apply({key: False})
    assert path.read_bytes() == before
    assert list(sync.report()["titles"][0]["errors"]) == [sync.ERRORS[7]]
    assert [p.name for p in path.parent.iterdir()] == ["a.mkv"]


@needs_tools
@pytest.mark.parametrize("silent", [False, True])
def test_sound_at_the_start_is_not_cut_off(library, silent):
    path = library / "Show" / "a.mkv"
    _film(path, 3)
    sync._check()
    key = sync.report()["titles"][0]["key"]
    before = path.read_bytes()
    # its own first 3 seconds are silent, those of the first track are not
    sync._apply({key: False})
    assert not sync._rows([key])[0]["error"]
    assert sync.report()["moved"] and path.read_bytes() != before
    row = sync._rows([key])[0]
    if silent:
        sync._undo([key])
        assert sync._lateness(path, 1, 240) == pytest.approx(3, abs=0.05)
        return
    before = path.read_bytes()
    with pytest.raises(tags.TagError, match="cut off"):
        sync._move(row, {"0": -3.0})
    assert path.read_bytes() == before


def test_a_correction_outlives_new_language_tags(library, monkeypatch):
    path = put(library)
    heard(monkeypatch, ["deu", "und"], {1: align.Fit(True, 0.0)})
    sync._check()
    sync._save(str(path), moved='{"1": -0.3}', moved_at="2026-01-01 00:00:00")
    os.utime(path, (OLD + 60, OLD + 60))
    heard(monkeypatch, ["deu", "jpn"], {1: align.Fit(True, 0.01)})
    sync._check()
    assert sync.report()["moved"][0]["files"] == 1
    # another file under the same name was never moved
    os.utime(path, (OLD + 120, OLD + 120))
    heard(monkeypatch, ["deu", "jpn"], {1: align.Fit(True, 0.3)})
    sync._check()
    assert sync.report()["moved"] == []


def test_endpoints(client, monkeypatch):
    calls = []
    monkeypatch.setattr(sync, "apply", lambda titles: calls.append(titles) or True)
    monkeypatch.setattr(sync, "undo", lambda titles: calls.append(titles) or True)
    assert client.get("/api/sound-sync").get_json()["titles"] == []
    post = client.post
    good = {"titles": {"/a": True}}
    assert post("/api/sound-sync/apply", json=good).status_code == 200
    assert post("/api/sound-sync/undo", json={"titles": ["/a"]}).status_code == 200
    assert calls == [{"/a": True}, ["/a"]]
    for body in ({}, [], {"titles": ["/a"]}, {"titles": {"/a": 1}}):
        assert post("/api/sound-sync/apply", json=body).status_code == 400
    for body in ({}, {"titles": {"/a": True}}, {"titles": [1]}):
        assert post("/api/sound-sync/undo", json=body).status_code == 400
    for name in ("list", "check", "stop", "apply", "undo"):
        assert f"api.sound_sync_{name}" in ADMIN_ENDPOINTS
