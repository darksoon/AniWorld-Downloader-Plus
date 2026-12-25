"""Audio tracks without a language: finding, naming, writing, taking back."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from aniworld_plus.web import audio_tags as tags
from aniworld_plus.web import db, history, paths, speech
from aniworld_plus.web.views import ADMIN_ENDPOINTS

OLD = time.time() - 3600


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    db.init_db()
    with db.session() as conn:
        conn.execute("DROP TABLE IF EXISTS homelab_audio_tags")
    tags._stop.clear()
    tags._state.update(phase="", done=0, total=0, last_run=None, note="")
    monkeypatch.setattr(tags, "speech_available", lambda: False)


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "Series"
    root.mkdir()
    monkeypatch.setattr(paths, "scan_bases", lambda: [root])
    monkeypatch.setattr(paths, "download_roots", lambda: [("Series", 7, root)])
    return root


def put(root, name, folder="Show"):
    path = root / folder / "Season 1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    os.utime(path, (OLD, OLD))
    return path


@pytest.fixture
def fake(monkeypatch):
    """Files whose tracks live in a dict instead of a container."""
    content = {}
    monkeypatch.setattr(
        tags,
        "_probe",
        lambda path: (
            (list(content[path.name]), 1400.0) if path.name in content else None
        ),
    )

    def write(path, languages, info):
        for track, code in languages.items():
            content[path.name][int(track)] = code
        return list(content[path.name])

    monkeypatch.setattr(tags, "_write", write)
    return content


def only(entries):
    assert len(entries) == 1
    return entries[0]


def guess_all(code):
    with db.session() as conn:
        conn.execute(
            "UPDATE homelab_audio_tags SET guesses = ?",
            (json.dumps({"0": [code, "speech"]}),),
        )


@pytest.mark.parametrize(
    ("votes", "language"),
    [
        ([{"de": 0.9}, {"de": 0.8}, {"en": 0.9}], None),  # 0.57 is not clear
        ([{"de": 0.99}, {"de": 0.98}, {"en": 0.5, "de": 0.4}], "deu"),
        ([{"ja": 0.9}, {"ja": 0.9}, {"ja": 0.9}], "jpn"),
        ([{"de": 0.99}], None),
        ([{"nn": 0.9}, {"nn": 0.9}], None),  # singing, usually
        ([], None),
    ],
)
def test_speech_only_counts_when_it_is_clear(votes, language):
    assert speech.decide(votes) == language


@pytest.mark.parametrize(
    ("name", "language"),
    [
        ("Show.S01E01.German.1080p.WEB.x264.mkv", "deu"),
        ("Show - S01E01 [GerDub].mkv", "deu"),
        ("Show.S01E01.German.DL.1080p.mkv", None),
        ("Show.S01E01.German.Subbed.mkv", None),
        ("The Germans - S01E01.mkv", None),
        ("The.German.Doctor.2013.1080p.mkv", None),
        ("Good.German.2006.mkv", None),
        ("Film.2010.German.OmU.mkv", None),
        ("Film.2010.German.1080p.mkv", "deu"),
    ],
)
def test_language_from_the_name(tmp_path, name, language):
    assert tags._from_name(tmp_path / name) == language


def test_check_lists_only_titles_with_untagged_tracks(library, fake):
    put(library, "S01E01.German.mkv")
    put(library, "b.mkv")
    put(library, "c.mkv", folder="Fine")
    fake.update({"S01E01.German.mkv": [""], "b.mkv": ["jpn", ""], "c.mkv": ["deu"]})
    tags._check()
    report = tags.report()
    entry = only(report["titles"])
    assert (entry["title"], entry["files"]) == ("Show", 2)
    assert entry["languages"] == {"deu": 1, "": 1}
    assert report["checked"] and report["last_run"] and not report["written"]


def test_the_history_knows_the_language(library, fake):
    path = put(library, "a.mkv")
    fake["a.mkv"] = [""]
    with db.session() as conn:
        conn.execute(history._TABLE)
        conn.execute(
            "INSERT INTO homelab_download_history (title, language, status, path)"
            " VALUES ('Show', 'German Sub', 'ok', ?)",
            (str(path),),
        )
    tags._check()
    assert only(tags.report()["titles"])["languages"] == {"jpn": 1}


def test_unchanged_files_are_read_once(library, fake, monkeypatch):
    put(library, "a.mkv")
    fake["a.mkv"] = [""]
    tags._check()
    monkeypatch.setattr(tags, "_probe", lambda path: pytest.fail("read again"))
    tags._check()


def test_deleted_files_leave_but_an_unmounted_library_keeps_its_records(library, fake):
    path = put(library, "a.mkv")
    put(library, "b.mkv")
    fake.update({"a.mkv": [""], "b.mkv": [""]})
    tags._check()
    path.unlink()
    tags._check()
    assert only(tags.report()["titles"])["files"] == 1
    shutil.rmtree(library)
    library.mkdir()
    tags._check()
    assert only(tags.report()["titles"])["files"] == 1


def test_write_and_take_back(library, fake):
    path = put(library, "a.mkv")
    fake["a.mkv"] = [""]
    tags._check()
    guess_all("deu")
    key = str(library / "Show")
    tags._apply({key: None})
    report = tags.report()
    assert fake["a.mkv"] == ["deu"] and not report["titles"]
    assert only(report["written"])["languages"] == {"deu": 1}
    tags._undo({key})
    assert fake["a.mkv"] == [""]
    assert only(tags.report()["titles"])["languages"] == {"deu": 1}
    assert not tags.report()["written"] and path.exists()


def test_uncertain_files_wait_for_a_choice(library, fake):
    put(library, "a.mkv")
    put(library, "b.mkv")
    fake.update({"a.mkv": [""], "b.mkv": ["", ""]})
    tags._check()
    key = str(library / "Show")
    tags._apply({key: None})
    assert fake == {"a.mkv": [""], "b.mkv": ["", ""]}
    tags._apply({key: "eng"})  # two tracks cannot both be what was chosen
    assert fake == {"a.mkv": ["eng"], "b.mkv": ["", ""]}


def test_name_and_speech_disagreeing_means_uncertain(library, fake):
    path = put(library, "S01E01.German.mkv")
    fake["S01E01.German.mkv"] = [""]
    tags._check()
    tags._store_heard(str(path), {"0": "jpn"})
    assert only(tags.report()["titles"])["languages"] == {"": 1}


@pytest.mark.parametrize("why", ["fresh", "linked", "type"])
def test_files_that_must_not_be_touched(library, fake, why):
    name = "a.webm" if why == "type" else "a.mkv"
    path = put(library, name)
    fake[name] = [""]
    if why == "fresh":
        os.utime(path)
    tags._check()
    guess_all("deu")
    if why == "linked":
        os.link(path, path.with_name("seed.bin"))
    tags._apply({str(library / "Show"): None})
    assert fake[name] == [""]
    text = next(iter(only(tags.report()["titles"])["errors"]))
    assert text in tags.ERRORS


def _make(path, tracks=1):
    command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x64:d=2"]
    for _ in range(tracks):
        command += ["-f", "lavfi", "-i", "sine=d=2"]
    for number in range(tracks + 1):
        command += ["-map", str(number)]
    subprocess.run([*command, "-c:v", "mpeg4", "-c:a", "aac", str(path)], check=True)
    os.utime(path, (OLD, OLD))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")
@pytest.mark.parametrize("suffix", [".mkv", ".mp4"])
@pytest.mark.parametrize("propedit", [True, False])
def test_real_files(library, monkeypatch, suffix, propedit):
    if propedit and not shutil.which("mkvpropedit"):
        pytest.skip("needs mkvpropedit")
    if not propedit:
        which = shutil.which
        monkeypatch.setattr(
            tags.shutil, "which", lambda n: None if n == "mkvpropedit" else which(n)
        )
    monkeypatch.setenv("LC_ALL", "xx_XX.UTF-8")
    path = put(library, f"a{suffix}")
    _make(path, tracks=2)
    tags._check()
    with db.session() as conn:
        conn.execute(
            "UPDATE homelab_audio_tags SET guesses = ?",
            (json.dumps({"1": ["deu", "speech"]}),),
        )
    key = str(library / "Show")
    tags._apply({key: None})
    assert tags._probe(path)[0] == ["", "deu"]
    tags._undo({key})
    assert tags._probe(path)[0] == ["", ""]
    assert tags.report()["titles"][0]["errors"] == {}
    assert [p.name for p in path.parent.iterdir()] == [path.name]


def test_a_changed_file_is_read_again(library, fake, monkeypatch):
    path = put(library, "a.mkv")
    fake["a.mkv"] = [""]
    tags._check()
    guess_all("eng")
    path.write_bytes(b"another video")
    os.utime(path, (OLD, OLD))
    key = str(library / "Show")
    tags._apply({key: None})  # what was recognised belonged to the old file
    assert fake["a.mkv"] == [""]
    assert only(tags.report()["titles"])["languages"] == {"": 1}
    tags._apply({key: "deu"})
    assert fake["a.mkv"] == ["deu"]


def test_a_replaced_file_leaves_the_list(library, fake):
    path = put(library, "a.mp4")
    fake["a.mp4"], fake["b.mkv"] = [""], [""]
    tags._check()
    guess_all("eng")
    path.unlink()
    put(library, "b.mkv")
    assert tags.report()["titles"] == []
    tags._apply({str(library / "Show"): None})
    entry = only(tags.report()["titles"])
    assert (Path(entry["path"]).name, entry["languages"]) == ("b.mkv", {"": 1})
    assert fake["b.mkv"] == [""]


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")


def _state_of(path):
    with db.session() as conn:
        return dict(
            conn.execute(
                "SELECT * FROM homelab_audio_tags WHERE path = ?", (str(path),)
            ).fetchone()
        )


def _make_avi(path, video="mpeg4"):
    command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi"]
    command += ["-i", "testsrc=s=320x240:d=3", "-f", "lavfi", "-i", "sine=d=3"]
    command += ["-c:v", video, "-bf", "2", "-c:a", "ac3", str(path)]
    subprocess.run(command, check=True)
    os.utime(path, (OLD, OLD))


@needs_ffmpeg
def test_avi_with_other_data_in_the_copy_stays(library, monkeypatch):
    path = put(library, "a.avi")
    _make_avi(path)
    tags._check()
    hashes = tags._hashes
    monkeypatch.setattr(
        tags, "_hashes", lambda p: hashes(p) if p == path else ["0,v,SHA256=0"]
    )
    tags._apply({str(library / "Show"): "deu"})
    assert [p.name for p in path.parent.iterdir()] == ["a.avi"]
    assert _state_of(path)["error"] == tags.ERRORS[5]


@needs_ffmpeg
@pytest.mark.parametrize("video", ["mpeg4", "libx264"])
def test_avi_becomes_mkv(library, video):
    path = put(library, "a.avi")
    _make_avi(path, video)
    sound = tags._contents(path)
    tags._check()
    assert only(tags.report()["titles"])["repack"] == 1
    key = str(library / "Show")
    tags._apply({key: "deu"})
    fresh = path.with_suffix(".mkv")
    assert [p.name for p in path.parent.iterdir()] == ["a.mkv"]
    assert tags._probe(fresh)[0] == ["deu"]
    assert tags._contents(fresh)[:2] == sound[:2]
    assert _state_of(fresh)["error"] is None
    assert only(tags.report()["written"])["languages"] == {"deu": 1}
    tags._undo({key})
    assert tags._probe(fresh)[0] == [""]


@needs_ffmpeg
def test_avi_never_replaces_another_file(library):
    path = put(library, "a.avi")
    _make(path)
    other = put(library, "a.mkv")
    before = path.read_bytes()
    tags._check()
    tags._apply({str(library / "Show"): "deu"})
    assert (path.read_bytes(), other.read_bytes()) == (before, b"video")
    assert _state_of(path)["error"] == tags.ERRORS[4]


@needs_ffmpeg
def test_a_file_replaced_during_the_copy_is_kept(library, monkeypatch):
    path = put(library, "a.mp4")
    _make(path)
    tags._check()
    run = tags._run

    def swapped(command):
        done = run(command)
        path.rename(path.with_name("a.mp4.upgrade"))
        path.write_bytes(b"the new download")
        return done

    monkeypatch.setattr(tags, "_run", swapped)
    tags._apply({str(library / "Show"): "deu"})
    assert path.read_bytes() == b"the new download"
    assert sorted(p.name for p in path.parent.iterdir()) == ["a.mp4", "a.mp4.upgrade"]


@needs_ffmpeg
def test_a_copy_that_lost_something_is_thrown_away(library, monkeypatch):
    path = put(library, "a.mp4")
    _make(path)
    before = path.read_bytes()
    tags._check()
    contents = tags._contents
    monkeypatch.setattr(
        tags,
        "_contents",
        lambda p: contents(p) if p != path else ([{"side_data_list": ["DOVI"]}], 0, 2),
    )
    tags._apply({str(library / "Show"): "deu"})
    assert path.read_bytes() == before
    assert _state_of(path)["error"] == tags.ERRORS[5]
    assert [p.name for p in path.parent.iterdir()] == ["a.mp4"]


def test_a_failed_copy_leaves_the_file_alone(library):
    path = put(library, "a.mp4")  # no video at all
    with pytest.raises(tags.TagError):
        tags._rewrite(path, {0: "ger"}, path.stat())
    assert path.read_bytes() == b"video"
    assert [p.name for p in path.parent.iterdir()] == ["a.mp4"]


def test_a_change_that_could_not_be_verified_can_be_taken_back(
    library, fake, monkeypatch
):
    path = put(library, "a.mkv")
    fake["a.mkv"] = [""]
    tags._check()
    probe, write = tags._probe, tags._write

    def written_but_unread(p, languages, info):
        write(p, languages, info)
        p.write_bytes(b"video with a tag")
        monkeypatch.setattr(tags, "_probe", lambda p: None)
        raise tags.TagError(tags.ERRORS[4])

    monkeypatch.setattr(tags, "_write", written_but_unread)
    key = str(library / "Show")
    tags._apply({key: "deu"})
    monkeypatch.setattr(tags, "_probe", probe)
    monkeypatch.setattr(tags, "_write", write)
    tags._check()
    assert only(tags.report()["written"])["languages"] == {"deu": 1}
    os.utime(path, (OLD, OLD))
    tags._check()
    tags._undo({key})
    assert fake["a.mkv"] == [""] and not tags.report()["written"]


def test_one_odd_file_does_not_stop_the_others(library, fake, monkeypatch):
    for name in ("a.mkv", "b.mkv"):
        put(library, name)
        fake[name] = [""]
    tags._check()
    write = tags._write

    def gone(path, languages, info):
        if path.name == "a.mkv":
            path.unlink()
        return write(path, languages, info)

    monkeypatch.setattr(tags, "_write", gone)
    tags._apply({str(library / "Show"): "deu"})
    assert fake["b.mkv"] == ["deu"]
    assert tags._state["done"] == 2


def test_names_no_database_can_hold_are_skipped(library, fake):
    path = put(library, "b.mkv")
    fake["b.mkv"] = [""]
    try:
        with open(os.fsencode(path.parent) + b"/a-M\xfcnchen.mkv", "wb"):
            pass
    except (OSError, UnicodeError):  # Windows refuses the bytes themselves
        pytest.skip("this file system only takes UTF-8")
    tags._check()
    assert only(tags.report()["titles"])["files"] == 1 and tags.report()["last_run"]


def test_a_file_being_merged_is_left_alone(library, fake):
    path = put(library, "a.mkv")
    fake["a.mkv"] = [""]
    tags._check()
    path.with_name("a.temp_audio.mkv").write_bytes(b"")
    tags._apply({str(library / "Show"): "deu"})
    assert fake["a.mkv"] == [""] and _state_of(path)["error"] == tags.ERRORS[1]


def test_a_reading_error_is_heard_again(library, fake):
    path = put(library, "a.mkv")
    fake["a.mkv"] = [""]
    tags._check()
    tags._store_heard(str(path), {"0": None}, complete=False)
    assert _state_of(path)["heard"] == 0
    tags._store_heard(str(path), {"0": "jpn"})
    assert _state_of(path)["heard"] == 1


def test_files_not_listened_to_yet_are_not_called_uncertain(library, fake, monkeypatch):
    path = put(library, "a.mkv")
    fake["a.mkv"] = [""]
    tags._check()
    assert only(tags.report()["titles"])["pending"] == 0  # nothing here could listen
    monkeypatch.setattr(tags, "speech_available", lambda: True)
    assert only(tags.report()["titles"])["pending"] == 1
    tags._store_heard(str(path), {"0": None})
    entry = only(tags.report()["titles"])
    assert entry["pending"] == 0 and entry["languages"] == {"": 1}


def test_a_multilingual_mark_counts_as_a_language(library, fake):
    put(library, "a.mkv")
    fake["a.mkv"] = ["mul"]
    tags._check()
    assert not tags.report()["titles"]


@pytest.mark.skipif(
    not (shutil.which("mkvpropedit") and shutil.which("ffmpeg")), reason="needs both"
)
def test_the_newer_matroska_field_counts(library):
    path = put(library, "a.mkv")
    _make(path)
    done = tags._call(
        ["mkvpropedit", str(path), "--edit", "track:a1", "--set", "language-ietf=ja"],
        30,
    )
    assert done.returncode in (0, 1)
    tags._check()
    assert not tags.report()["titles"]


@pytest.mark.skipif(
    not (shutil.which("mkvpropedit") and shutil.which("ffmpeg")), reason="needs both"
)
def test_a_language_in_capital_letters_counts(library):
    from aniworld_plus.models.common.common import check_downloaded
    from aniworld_plus.web import library_upgrades

    path = put(library, "a.mkv")
    _make(path)
    xml = library / "tags.xml"
    xml.write_text(
        "<Tags><Tag><Targets/><Simple><Name>LANGUAGE</Name>"
        "<String>ger</String></Simple></Tag></Tags>"
    )
    done = tags._call(["mkvpropedit", str(path), "--tags", f"track:a1:{xml}"], 30)
    assert done.returncode in (0, 1)
    tags._check()
    assert not tags.report()["titles"]
    assert check_downloaded(path)["audio_langs"] == {"deu"}
    data, _error = library_upgrades._ffprobe(path)
    assert library_upgrades._facts(data)["audio"][0][0] in ("ger", "deu")


class Model:
    def __init__(self, *answers):
        self.answers = list(answers)

    def detect_language(self, samples):
        return None, None, list(self.answers.pop(0).items())


class Sound(list):
    def __init__(self):
        super().__init__([0] * speech.RATE * 6)


def test_the_third_spot_only_when_needed(monkeypatch):
    monkeypatch.setattr(speech, "_samples", lambda *a: Sound())
    clear = Model({"de": 0.95}, {"de": 0.97})
    assert speech.listen(clear, "x", 0, 1400) == ("deu", True)
    split = Model({"de": 0.95}, {"en": 0.6, "de": 0.3}, {"de": 0.9})
    assert speech.listen(split, "x", 0, 1400) == ("deu", True)


def test_unknown_length_and_reading_errors_give_no_language(monkeypatch):
    def broken(*args):
        raise OSError("gone")

    monkeypatch.setattr(speech, "_samples", broken)
    assert speech.listen(Model(), "x", 0, 0.0) == (None, True)
    assert speech.listen(Model(), "x", 0, 1400) == (None, False)


def test_stop_ends_a_silent_speech_process(library, fake, monkeypatch):
    put(library, "a.mkv")
    fake["a.mkv"] = [""]
    popen = subprocess.Popen
    monkeypatch.setattr(tags, "speech_available", lambda: True)
    monkeypatch.setattr(
        tags.subprocess,
        "Popen",
        lambda command, **more: popen(
            [command[0], "-c", "import time; time.sleep(60)"], **more
        ),
    )
    assert tags.start_check()
    for _ in range(100):
        if tags._child is not None:
            break
        time.sleep(0.05)
    tags.stop()
    for _ in range(100):
        if not tags.is_running():
            break
        time.sleep(0.05)
    assert not tags.is_running() and not tags.report()["note"]


def test_only_one_job_at_a_time():
    assert tags._lock.acquire(blocking=False)
    try:
        assert tags.start_check() is False and tags.report()["running"]
    finally:
        tags._lock.release()


def test_endpoints(client, monkeypatch):
    calls = []
    monkeypatch.setattr(tags, "apply", lambda titles: calls.append(titles) or True)
    monkeypatch.setattr(tags, "undo", lambda titles: calls.append(titles) or True)
    assert client.get("/api/audio-tags").get_json()["titles"] == []
    post = client.post
    assert (
        post("/api/audio-tags/apply", json={"titles": {"/a": None}}).status_code == 200
    )
    assert post("/api/audio-tags/undo", json={"titles": ["/a"]}).status_code == 200
    assert calls == [{"/a": None}, ["/a"]]
    for body in ({}, [], {"titles": ["/a"]}, {"titles": {"/a": "xx"}}):
        assert post("/api/audio-tags/apply", json=body).status_code == 400
    for body in ({}, {"titles": {"/a": None}}, {"titles": [1]}):
        assert post("/api/audio-tags/undo", json=body).status_code == 400
    for name in ("list", "check", "stop", "apply", "undo"):
        assert f"api.audio_tags_{name}" in ADMIN_ENDPOINTS
