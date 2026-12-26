"""Better copies for films that did not come from this tool."""

import json
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from aniworld_plus.playwright import captcha
from aniworld_plus.web import db, history, paths, upgrades
from aniworld_plus.web import library_upgrades as lib

URL = "https://megakino33.com/films/1-ponyo.html"


def facts(width=1280, height=720, codec="hevc", rate=900_000, minutes=100, **more):
    return {
        "width": width,
        "height": height,
        "codec": codec,
        "bitrate": rate,
        "duration": minutes * 60.0,
        "audio": [["ger", 2]],
        **more,
    }


FULL = facts(1920, 1040, "h264", 2_500_000)


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    db.init_db()
    monkeypatch.setattr(lib, "RETRY_PAUSE", 0)
    monkeypatch.setattr(lib, "BROKEN_PAUSE", 0)
    monkeypatch.setattr(upgrades, "_push", lambda *texts: None)
    monkeypatch.setattr("aniworld_plus.web.completeness._pace", lambda *a: None)


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "Movies"
    root.mkdir()
    monkeypatch.setattr(paths, "scan_bases", lambda: [root])
    monkeypatch.setattr(paths, "download_roots", lambda: [("Films", 7, root)])
    return root


def film(root, folder="Ponyo (2008)", name="Ponyo.2008x264.Bluray-720p.mkv", nfo=True):
    path = root / folder
    path.mkdir()
    (path / name).write_bytes(b"old")
    if nfo:
        (path / "movie.nfo").write_text(
            "<movie><title>Ponyo - Das große Abenteuer am Meer</title>"
            "<originaltitle>Ponyo</originaltitle><year>2008</year>"
            "<imdbid>tt0876563</imdbid><runtime>100</runtime></movie>",
            encoding="utf-8",
        )
    return path / name


@pytest.mark.parametrize(
    ("name", "rank"),
    [
        ("Elio.2025x264.CAM.mkv", 0),
        ("Elemental.2023x264.TELESYNC.mkv", 1),
        ("Mortal.Kombat.II.2026.German.5.1.AC3.MD.1080p.DCPRip.x265-MK.mkv", 2),
        ("Scary.Movie.6.2026.German.AC3.LD.1080p.WEBRIP.H265-LDO.mkv", 2),
        ("Elemental.2023.German.EAC3.DL.1080p.WEB.x265-VECTOR.mkv", 3),
        # the title is not the release
        ("Walk.the.Line.2005.German.1080p.BluRay.mkv", 3),
        ("Cam (2018).mkv", None),
        ("Line of Duty.mkv", None),
        ("Some.Film.TELESYNC.mkv", 1),
        ("Alien.1979.German.DTS.1080p.BluRay.mkv", 3),
    ],
)
def test_release_rank(name, rank):
    assert lib.release_rank(name) == rank


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((1920, 804), 1080),
        ((1440, 1080), 1080),
        ((1728, 720), 720),
        ((1280, 536), 720),
        ((720, 576), 480),
        ((3840, 1600), 2160),
        ((0, 0), 0),
    ],
)
def test_size_class_survives_cropping(size, expected):
    assert lib.size_class(*size) == expected


def low(**more):
    return {"reason": "low", "old": facts(), "year": 2008, **more}


@pytest.mark.parametrize(
    ("detail", "new", "good"),
    [
        (low(), FULL, True),
        (low(), facts(1728, 720, "h264", 2_500_000), False),  # "1080p" on paper
        (low(), facts(1920, 1040, "h264", 1_200_000), False),  # starved
        (low(old=facts(rate=4_400_000)), FULL, False),  # a good BluRay rip
        (low(), facts(1920, 1040, "h264", 0), False),
        (low(), {**FULL, "duration": 60 * 80.0}, False),
        (low(), {**FULL, "duration": 60 * 130.0}, False),
        (low(long_cut=True), {**FULL, "duration": 60 * 95.0}, False),
        ({**low(), "reason": "cam", "old": facts(1920, 1040)}, facts(), True),
        ({**low(), "reason": "sound", "old": facts(1920, 1040)}, facts(), False),
        ({"reason": "broken", "old": {"broken": True}, "runtime": 100}, FULL, True),
        ({"reason": "broken", "old": {"broken": True}, "runtime": 60}, FULL, False),
        ({"reason": "broken", "old": {"broken": True}}, FULL, True),
        # an nfo that repeats the file's length: the page knows better
        (
            low(reason="cam", old=facts(minutes=85), runtime=85, page_runtime=99),
            FULL,
            True,
        ),
        (low(old=facts(minutes=85), page_runtime=99), FULL, False),  # low only
        # SD to 720p: twice the picture may cost some bits, but not all of them
        (
            low(old=facts(720, 390, rate=960_000)),
            facts(1328, 720, "h264", 1_450_000),
            True,
        ),
        (
            low(old=facts(720, 390, rate=960_000)),
            facts(1328, 720, "h264", 900_000),
            False,
        ),
        (
            low(old=facts(720, 300, rate=2_250_000)),
            facts(1728, 720, "h264", 1_430_000),
            False,
        ),
        # a cinema copy without its credits: the official length decides
        (low(reason="cam", old=facts(minutes=85), runtime=100), FULL, True),
        (low(reason="cam", old=facts(minutes=85), runtime=85), FULL, False),
        (low(reason="cam", old=facts(minutes=115), runtime=100), FULL, False),
    ],
)
def test_what_counts_as_better(detail, new, good):
    assert lib.better(detail, new)[0] is good


def test_the_playlist_gives_the_average_of_the_largest_picture():
    text = (
        "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=640x360\na\n"
        "#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080,"
        "AVERAGE-BANDWIDTH=2000000\nb\n"
    )
    assert lib.playlist_bitrate(text) == 2_000_000
    assert lib.playlist_bitrate("#EXT-X-STREAM-INF:BANDWIDTH=3000000") == 2_000_000
    assert lib.playlist_bitrate("") == 0


@pytest.mark.parametrize(
    ("found", "fit"),
    [
        ("Ponyo", "exact"),
        ("Ponyo - Das große Abenteuer am Meer (Extended)", "exact"),
        ("Ponyo: Das grosse", None),
        ("Totoro", None),
        ("Ponyo 2", "part"),  # year and length have to tell these apart
    ],
)
def test_titles(found, fit):
    wanted = ["Ponyo - Das große Abenteuer am Meer", "Ponyo"]
    result = lib._titles_fit(wanted, found)
    assert result == fit or (fit is None and result == "part")


def test_a_cinema_label_or_a_silent_page_is_refused():
    now = {"year": 9999}
    assert not lib._label_ok("megakino", "CAM/MD", low())
    assert not lib._label_ok("megakino", "HD/MD", low())
    assert lib._label_ok("megakino", "HD", now)
    assert not lib._label_ok("filmo", "", now)
    assert lib._label_ok("mediathek", "", now)  # no cinema copies there
    assert lib._label_ok("filmo", "", low())
    assert not lib._label_ok("filmpalast", "Ponyo.2008.1080p.WEB.x264-X", low())
    assert lib._label_ok("filmpalast", "Ponyo.2008.German.1080p.WEB.x264-X", now)


def test_the_scan_follows_the_disk(library, monkeypatch):
    path = film(library)
    good = film(library, "Good (2020)", "Good.2020.1080p.mkv")
    film(library, "Show (2020)", "Show S01E01.mkv", nfo=False)
    table = {str(path): facts(), str(good): FULL}
    monkeypatch.setattr(lib, "measure_file", lambda p: table[str(p)])
    assert lib.scan() == 1
    (entry,) = upgrades.entries()
    assert (entry["kind"], entry["label"], entry["status"]) == (
        "library",
        "720p",
        "watching",
    )
    detail = lib.detail_of(entry)
    assert detail["titles"][:2] == ["Ponyo - Das große Abenteuer am Meer", "Ponyo"]
    assert (detail["year"], detail["imdb"]) == (2008, "tt0876563")
    # replaced by another tool under the same name
    table[str(path)] = FULL
    assert lib.scan() == 0
    assert upgrades.entries() == []


def test_an_unjudged_file_decides_nothing(library, monkeypatch):
    path = film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    lib.scan()
    monkeypatch.setattr(lib, "measure_file", lambda p: None)
    lib.scan()
    assert [e["path"] for e in upgrades.entries()] == [str(path)]


def test_a_film_ignored_by_hand_stays_ignored(library, monkeypatch):
    film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    lib.scan()
    upgrades.dismiss(upgrades.entries()[0]["id"])
    monkeypatch.setattr(lib, "find", lambda d: pytest.fail("searched"))
    assert lib.run() == []
    assert upgrades.entries()[0]["status"] == "dismissed"


def test_a_file_is_measured_once(tmp_path, monkeypatch):
    path = tmp_path / "a.mkv"
    path.write_bytes(b"x")
    calls = []
    data = {
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720},
            {
                "codec_type": "video",
                "codec_name": "png",
                "width": 4000,
                "height": 4000,
                "disposition": {"attached_pic": 1},
            },
            {"codec_type": "audio", "channels": 6, "tags": {"language": "ger"}},
        ],
        "format": {"duration": "60", "bit_rate": "1000"},
    }
    monkeypatch.setattr(
        lib, "_ffprobe", lambda p, h=None: calls.append(p) or (data, "")
    )
    first = lib.measure_file(path)
    assert (first["width"], first["audio"]) == (1280, [["ger", 6]])
    assert lib.measure_file(path) == first
    assert len(calls) == 1
    path.write_bytes(b"longer")
    lib.measure_file(path)
    assert len(calls) == 2


def test_only_a_broken_file_is_called_broken(tmp_path, monkeypatch):
    path = tmp_path / "a.mkv"
    path.write_bytes(b"x")
    for error, broken in (
        ("EBML header parsing failed", True),
        ("probe timed out", False),
        ("ffprobe missing", False),
        ("a.mkv: Input/output error", False),
    ):
        monkeypatch.setattr(lib, "_ffprobe", lambda p, h=None, e=error: ({}, e))
        assert bool(lib.measure_file(path)) is broken


def test_an_older_ffprobe_is_asked_without_the_new_option(monkeypatch):
    calls = []

    def run(target, headers=None, options=(), fields=None):
        calls.append(options)
        if "-extension_picky" in options:
            return {}, "Unrecognized option 'extension_picky'."
        return {"streams": []}, ""

    monkeypatch.setattr(lib, "_run_ffprobe", run)
    assert lib._ffprobe("https://x/a.m3u8?t=1") == ({"streams": []}, "")
    assert len(calls) == 2
    lib._ffprobe("/films/a.mkv")
    assert calls[2:] == [()]


class _Page:
    quality_label = "HD"
    release_year = 2008
    is_series = False
    stream_url = "https://cdn.example/master.m3u8"

    def __init__(self, url, **_options):
        self.url = url

    @property
    def provider_data(self):
        from aniworld_plus.config import Audio, Subtitles

        return {(Audio.GERMAN, Subtitles.NONE): {"VOE": "x"}}


def _site(monkeypatch, page=_Page, stream=FULL, title="Ponyo"):
    monkeypatch.setattr(
        "aniworld_plus.web.sitesearch.search",
        lambda site, q, **_k: (
            [{"title": title, "url": URL}] if site == "megakino" else []
        ),
    )
    monkeypatch.setattr(
        "aniworld_plus.providers.resolve_provider",
        lambda url: SimpleNamespace(episode_cls=page),
    )
    monkeypatch.setattr(lib, "measure_stream", lambda url, headers=None: dict(stream))
    monkeypatch.setattr(lib, "sample_bitrate", lambda *a: 0)


def _detail(**more):
    return low(titles=["Ponyo - Das große Abenteuer am Meer", "Ponyo"], **more)


def test_a_measured_hit_is_found(monkeypatch):
    _site(monkeypatch)
    hit, _notes, _complete = lib.find(_detail())
    assert (hit["site"], hit["provider"], hit["url"]) == ("megakino", "VOE", URL)


def test_another_year_or_a_small_stream_is_no_hit(monkeypatch):
    _site(monkeypatch)
    assert lib.find(_detail(year=1999) | {"year": 1999})[0] is None
    _site(monkeypatch, stream=facts(1728, 720, "h264", 2_500_000))
    hit, notes, complete = lib.find(_detail())
    assert hit is None
    assert notes == ["megakino/VOE: only 720p"]
    assert complete


def _numbered(number, year=2008):
    class Page(_Page):
        release_year = year
        _html = f'<a href="https://www.imdb.com/title/{number}/">IMDb</a>'

    return Page


def test_the_same_number_settles_a_title_that_only_partly_fits(monkeypatch):
    # another year and a longer title, but the page names the same film
    _site(monkeypatch, page=_numbered("tt0876563", 2010), title="Ponyo am Meer")
    hit, _notes, _complete = lib.find(_detail(imdb="tt0876563"))
    assert hit and hit["url"] == URL


def test_another_number_is_another_film(monkeypatch):
    _site(monkeypatch, page=_numbered("tt7777777"))
    assert lib.find(_detail(imdb="tt0876563"))[0] is None


def test_without_a_clear_number_the_title_decides(monkeypatch):
    _site(monkeypatch, page=_numbered("tt7777777 tt0876563"))
    assert lib.find(_detail(imdb="tt0876563"))[0]
    _site(monkeypatch, page=_numbered("tt7777777"))
    assert lib.find(_detail(imdb=None))[0]


def test_a_number_in_the_search_result_needs_no_title(monkeypatch):
    opened = []

    class Page(_Page):
        release_year = 2008

        def __init__(self, url, **options):
            opened.append(url)
            self._title_data = {"imdb_id": "tt0876563"}
            super().__init__(url, **options)

    _site(monkeypatch, page=Page)
    base = "https://moflix-stream.xyz/titles/"
    monkeypatch.setattr(
        "aniworld_plus.web.sitesearch.search",
        lambda site, q, **_k: (
            [
                {"title": "Ponyo", "url": base + "1", "imdb_id": "tt7777777"},
                {"title": "Gake no ue", "url": base + "2", "imdb_id": "tt0876563"},
            ]
            if site == "moflix"
            else []
        ),
    )
    found = list(lib._pages("moflix", _detail(imdb="tt0876563"), []))
    assert [(fit, url) for fit, url, _page in found] == [("exact", base + "2")]
    assert opened == [base + "2"]


def test_nobody_is_asked_for_a_captcha(monkeypatch):
    seen = []

    class Page(_Page):
        @property
        def stream_url(self):
            seen.append(captcha.solve_captcha_page("https://voe.sx/e/x"))
            return "https://cdn.example/a.m3u8"

    _site(monkeypatch, page=Page)
    monkeypatch.setattr(captcha, "_browser", lambda *a, **k: pytest.fail("window"))
    lib.find(_detail())
    assert seen == [None]
    assert not getattr(captcha._local, "unattended", False)


def test_a_hit_is_offered_and_never_swapped_alone(library, monkeypatch):
    film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    _site(monkeypatch)
    monkeypatch.setattr(
        upgrades, "start_swap", lambda i: pytest.fail("swapped by itself")
    )
    assert upgrades.run_check()["library"] == 1
    (entry,) = upgrades.entries()
    assert (entry["status"], entry["new_label"], entry["provider"]) == (
        "available",
        "1080p",
        "VOE",
    )
    # searched once, not every run
    monkeypatch.setattr(lib, "find", lambda d: pytest.fail("again"))
    assert upgrades.run_check()["library"] == 0


def test_no_hit_waits_a_week(library, monkeypatch):
    film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    calls = []
    monkeypatch.setattr(lib, "find", lambda d: calls.append(1) or (None, ["x"], True))
    lib.run()
    lib.run()
    assert len(calls) == 1
    upgrades._update(upgrades.entries()[0]["id"], checked_at="2020-01-01 00:00:00")
    lib.run()
    assert len(calls) == 2


def test_switched_off_nothing_is_read(monkeypatch):
    monkeypatch.setenv("ANIWORLD_UPGRADE_LIBRARY", "0")
    monkeypatch.setattr(lib, "scan", lambda: pytest.fail("scanned"))
    assert lib.run() == []


# ---------------------------------------------------------------------------
# The swap
# ---------------------------------------------------------------------------
GOOD = {"duration": 6000.0, "has_video": 1, "has_audio": 1, "error": None}
BAD = {"duration": None, "has_video": 0, "has_audio": 0, "error": "EBML header"}


def _swap(library, monkeypatch, new_facts=FULL, old_probe=GOOD, reason="low"):
    path = film(library)
    old = {"broken": True} if reason == "broken" else facts()
    entry_id = upgrades._upsert(
        "library",
        path,
        title="Ponyo",
        source_url=URL,
        series_url=URL,
        provider="VOE",
        label="720p",
        detail=json.dumps({"reason": reason, "old": old, "runtime": 100}),
    )
    upgrades._update(entry_id, status="available", new_label="1080p")
    monkeypatch.setattr("aniworld_plus.web.filehealth.available", lambda: True)
    monkeypatch.setattr(
        upgrades, "_probe", lambda p: old_probe if "x264" in str(p) else GOOD
    )
    monkeypatch.setattr("aniworld_plus.web.worker.ensure_started", lambda: None)
    monkeypatch.setattr(lib, "measure_file", lambda p: new_facts)
    queue_id = upgrades.start_swap(entry_id)
    assert path.exists(), "in place until the download starts"
    upgrades.begin(db.get_queue_item(queue_id), URL)
    assert not path.exists()
    new = library / "Ponyo Das Abenteuer (2008)" / "Ponyo Das Abenteuer (2008).mkv"
    new.parent.mkdir()
    new.write_bytes(b"new")
    (new.parent / "movie.nfo").write_text("x")
    history.record(
        queue_id=queue_id,
        item={"title": "Ponyo", "series_url": URL, "language": "German Dub"},
        episode_url=URL,
        status="ok",
        hoster="VOE",
        path=new,
    )
    with db.session() as conn:
        conn.execute("UPDATE download_queue SET status='completed'")
    return entry_id, path, new


def test_the_new_film_moves_into_the_old_folder(library, monkeypatch):
    entry_id, path, new = _swap(library, monkeypatch)
    assert upgrades.settle_swaps() == (1, 0)
    home = path.parent / "Ponyo (2008).mkv"
    assert home.read_bytes() == b"new"
    assert sorted(os.listdir(path.parent)) == ["Ponyo (2008).mkv", "movie.nfo"]
    assert not new.parent.exists()
    entry = upgrades.get(entry_id)
    assert (entry["status"], entry["path"]) == ("done", str(home))
    with db.session() as conn:
        rows = conn.execute("SELECT path FROM homelab_download_history").fetchall()
    assert [r[0] for r in rows] == [str(home)]


def test_a_smaller_picture_than_promised_brings_the_old_film_back(library, monkeypatch):
    entry_id, path, new = _swap(library, monkeypatch, new_facts=facts())
    assert upgrades.settle_swaps() == (0, 1)
    assert path.read_bytes() == b"old"
    assert not new.exists()
    assert upgrades.get(entry_id)["status"] == "failed"


def test_an_unjudged_new_film_waits(library, monkeypatch):
    entry_id, _path, new = _swap(library, monkeypatch, new_facts=None)
    assert upgrades.settle_swaps() == (0, 0)
    assert new.exists()
    assert upgrades.get(entry_id)["status"] == "queued"


def test_a_broken_film_can_be_replaced(library, monkeypatch):
    _swap(library, monkeypatch, old_probe=BAD, reason="broken")
    assert upgrades.settle_swaps() == (1, 0)


def test_foreign_files_keep_the_download_folder(library, monkeypatch):
    _id, _path, new = _swap(library, monkeypatch)
    (new.parent / "notes.txt").write_text("mine")
    upgrades.settle_swaps()
    assert (new.parent / "notes.txt").exists()


def test_an_old_table_gets_the_new_column():
    with db.session() as conn:
        conn.execute("DROP TABLE IF EXISTS homelab_upgrades")
        conn.execute(upgrades._SCHEMA.replace("    detail TEXT,\n", ""))
    assert upgrades.entries() == []
    with db.session() as conn:
        names = {r[1] for r in conn.execute("PRAGMA table_info(homelab_upgrades)")}
    assert "detail" in names


def test_the_endpoint_shows_facts_but_no_notes(client, library, monkeypatch):
    film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    monkeypatch.setattr(lib, "find", lambda d: (None, ["secret note"], True))
    lib.run()
    response = client.get("/api/upgrades")
    (entry,) = response.get_json()["entries"]
    assert entry["old"]["width"] == 1280
    assert entry["reason"] == "low"
    assert "secret note" not in response.get_data(as_text=True)


# ---------------------------------------------------------------------------
# Searched, or only tried
# ---------------------------------------------------------------------------
def _failing(monkeypatch, *errors):
    """measure_stream that raises these in turn, then gives a good stream."""
    left, calls = list(errors), []

    def measure(url, headers=None):
        calls.append(url)
        if left:
            raise LookupError(left.pop(0))
        return dict(FULL)

    _site(monkeypatch)
    monkeypatch.setattr(lib, "measure_stream", measure)
    return calls


def test_a_stream_that_fails_once_is_asked_again(monkeypatch):
    _failing(monkeypatch, "Error when loading first segment")
    hit, _notes, complete = lib.find(_detail())
    assert hit["provider"] == "VOE"
    assert complete


def test_a_dead_link_is_an_answer_and_silence_is_not(monkeypatch):
    calls = _failing(monkeypatch, "VOE video unavailable (HTTP 404)")
    hit, notes, complete = lib.find(_detail())
    assert (hit, notes, complete) == (None, ["megakino/VOE: dead link"], True)
    assert len(calls) == 1

    _failing(monkeypatch, *["no video in the stream"] * 3)
    hit, notes, complete = lib.find(_detail())
    assert (hit, notes, complete) == (None, ["megakino/VOE: no answer"], False)


def test_a_failed_search_is_not_a_finished_one(monkeypatch):
    def search(site, q, raise_errors=False):
        assert raise_errors
        if site == "moflix":
            raise RuntimeError("challenge")
        return []

    monkeypatch.setattr("aniworld_plus.web.sitesearch.search", search)
    hit, notes, complete = lib.find(_detail())
    assert (hit, notes, complete) == (None, ["moflix: RuntimeError"], False)


def test_an_unfinished_search_comes_back_soon_but_not_forever(library, monkeypatch):
    film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    calls = []
    monkeypatch.setattr(
        lib, "find", lambda d: calls.append(1) or (None, ["moflix: X"], False)
    )

    def hours_ago(hours):
        stamp = datetime.now(UTC) - timedelta(hours=hours)
        upgrades._update(
            upgrades.entries()[0]["id"], checked_at=f"{stamp:%Y-%m-%d %H:%M:%S}"
        )

    lib.run()
    lib.run()
    assert len(calls) == 1
    for _again in range(lib.MAX_RETRIES + 3):
        hours_ago(6)
        lib.run()
    assert len(calls) == 1 + lib.MAX_RETRIES
    hours_ago(24 * 8)
    lib.run()
    assert len(calls) == 2 + lib.MAX_RETRIES


def test_the_scan_keeps_what_the_search_found_out(library, monkeypatch):
    film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    monkeypatch.setattr(lib, "find", lambda d: (None, ["a/B: dead link"], True))
    lib.run()
    lib.scan()
    assert lib.detail_of(upgrades.entries()[0])["notes"] == ["a/B: dead link"]


def test_the_summary_counts():
    assert lib.summary({}) is None
    notes = ["megakino: CAM/MD", "filmo: no label", "moflix: MoflixError"]
    notes += ["a/B: dead link", "a/C: only 720p", "a/D: no answer"]
    assert lib.summary({"notes": notes, "retries": 1}) == {
        "measured": 1,
        "dead": 1,
        "cinema": 2,
        "complete": False,
    }


# ---------------------------------------------------------------------------
# The real bitrate, and the sound
# ---------------------------------------------------------------------------
def _packets(points, rate, seconds=5):
    return [
        {"pts_time": str(p + s), "size": str(rate // 8)}
        for p in points
        for s in range(seconds)
    ]


def test_the_bitrate_is_read_from_the_stream(monkeypatch):
    asked = []

    def probe(url, headers, options, fields):
        asked.append(options)
        return {"packets": _packets((100, 900, 2000, 3000), 800_000)}, ""

    monkeypatch.setattr(lib, "_ffprobe", probe)
    rate = lib.sample_bitrate("https://x/a.m3u8", {}, {"duration": 6000, "stream": 2})
    assert rate == 1_000_000 + lib.AUDIO_RATE
    assert asked[0][:2] == ("-select_streams", "2")
    # one scene says nothing, and neither does an error
    monkeypatch.setattr(
        lib, "_ffprobe", lambda *a: ({"packets": _packets((5,), 9)}, "")
    )
    assert lib.sample_bitrate("u", {}, {"duration": 6000}) == 0
    monkeypatch.setattr(lib, "_ffprobe", lambda *a: ({}, "probe timed out"))
    assert lib.sample_bitrate("u", {}, {"duration": 6000}) == 0


def test_a_swap_says_what_the_sound_loses():
    old = {"audio": [["ger", 6], ["eng", 6]]}
    assert lib.losses(old, {"audio": [["und", 2]]}) == ["surround", "eng"]
    assert lib.losses(old, {"audio": [["deu", 6], ["eng", 2]]}) == []
    assert lib.losses({"audio": [["ger", 2]]}, {"audio": [["und", 2]]}) == []
    assert lib.losses({"broken": True}, FULL) == []


def test_a_file_that_fails_once_is_not_broken(tmp_path, monkeypatch):
    path = tmp_path / "a.mkv"
    path.write_bytes(b"x")
    answers = [
        ({}, "EBML header parsing failed"),
        (
            {
                "streams": [{"codec_type": "video", "width": 1280, "height": 720}],
                "format": {"duration": "60", "bit_rate": "1000"},
            },
            "",
        ),
    ]
    monkeypatch.setattr(lib, "_ffprobe", lambda p, h=None: answers.pop(0))
    assert lib.measure_file(path)["width"] == 1280


@pytest.mark.parametrize(
    ("path", "known"),
    [
        ("films/1-ponyo.html", True),
        ("adventure/4166-alles-steht-kopf-2.html", True),
        ("multfilm/12-sing.html", True),
        ("adventure/", False),
        ("index.php?do=search", False),
    ],
)
def test_megakino_pages_of_every_genre_are_known(path, known):
    from aniworld_plus.config import MEGAKINO_SERIES_PATTERN

    url = f"https://megakino33.com/{path}"
    assert bool(MEGAKINO_SERIES_PATTERN.match(url)) is known


def test_a_click_during_the_search_wins(library, monkeypatch):
    film(library)
    monkeypatch.setattr(lib, "measure_file", lambda p: facts())
    hit = {"url": URL, "site": "megakino", "provider": "VOE", "facts": FULL}

    def find(detail):
        upgrades.dismiss(upgrades.entries()[0]["id"])
        return hit, [], True

    monkeypatch.setattr(lib, "find", find)
    assert lib.run() == []
    assert upgrades.entries()[0]["status"] == "dismissed"


def test_other_spellings_are_the_same_film():
    fits = lib._titles_fit
    assert fits(["Ponyo - Das große Abenteuer"], "Ponyo - Das grosse Abenteuer")
    assert fits(["Kaetzchen im All"], "Kätzchen im All") == "exact"
    assert fits(["KonoSuba Legend of Crimson"], "KonoSuba: Te Legend of Crimson")
    assert not fits(["Natürlich blond 2 - Jetzt"], "Natürlich blond 3 - Jetzt")


def test_what_is_searched():
    detail = low(
        titles=["Der Imaginäre: Ein Film", "屋根裏のラジャー", "The Imaginary"]
    )
    assert lib._search_titles(detail) == [
        "Der Imaginäre: Ein Film",
        "The Imaginary",
        "Der Imaginäre",
    ]
    assert lib._search_titles(low(titles=["崖の上のポニョ"])) == ["崖の上のポニョ"]


def test_dead_links_do_not_use_up_the_tries(monkeypatch):
    class Page(_Page):
        @property
        def provider_data(self):
            from aniworld_plus.config import Audio, Subtitles

            names = ("Vidoza", "Vidmoly", "Filemoon", "VOE")
            return {(Audio.GERMAN, Subtitles.NONE): dict.fromkeys(names, "x")}

    _site(monkeypatch, page=Page)

    def measure(url, provider):
        if provider != "VOE":
            raise LookupError("dead link")
        return dict(FULL), "https://cdn.example/master.m3u8"

    monkeypatch.setattr(lib, "_measure", measure)
    assert lib.find(_detail())[0]["provider"] == "VOE"
