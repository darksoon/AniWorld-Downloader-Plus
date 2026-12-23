"""FFmpeg input options for HLS and progressive streams."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import ffmpeg
import pytest

from aniworld_plus.models import AniworldEpisode
from aniworld_plus.models.common import common, hls


def test_manual_hls_reports_segment_progress_in_terminal(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANIWORLD_HLS_CONCURRENCY", "1")
    session = Mock()
    session.get.side_effect = [
        Mock(text="#EXTM3U\n#EXTINF:2,\na.js\n#EXTINF:2,\nb.js\n#EXT-X-ENDLIST"),
        Mock(content=b"first"),
        Mock(content=b"second"),
    ]
    monkeypatch.setattr(common.niquests, "Session", lambda: session)
    monkeypatch.setattr(common.sys.stderr, "isatty", lambda: True)

    common._download_hls_manual(
        "https://cdn.example/movie.m3u8", {}, tmp_path / "movie.ts", "Movie"
    )

    output = capsys.readouterr().err
    assert "Movie" in output
    assert "50.0% | 1/2" in output
    assert "100.0% | 2/2" in output
    assert not common.get_ffmpeg_progress()["active"]


@pytest.mark.parametrize(
    "stream_url,streamed",
    [
        ("https://cdn.example/hls/master.m3u8?t=1", False),
        ("https://cdn.example/video.mp4", True),
    ],
)
def test_hls_inputs_do_not_reconnect_as_a_stream(
    tmp_path, monkeypatch, stream_url, streamed
):
    monkeypatch.setattr(common, "platform", SimpleNamespace(system=lambda: "Linux"))
    monkeypatch.setenv("ANIWORLD_NAMING_TEMPLATE", "{title} S{season}E{episode}.mkv")
    episode = AniworldEpisode(
        "https://aniworld.to/anime/stream/example/staffel-1/episode-1",
        series=SimpleNamespace(
            title_cleaned="Example", release_year="2024", imdb="tt1"
        ),
        season=SimpleNamespace(season_number=1),
        episode_number=1,
        title_en="Title",
        selected_path=tmp_path,
        selected_language="German Sub",
    )
    monkeypatch.setattr(type(episode), "provider_attempt_order", lambda self: ("VOE",))
    monkeypatch.setattr(type(episode), "stream_url", stream_url)
    options = []

    def download(url, temp_full, input_kwargs, *args):
        options.append(dict(input_kwargs))
        temp_full.write_bytes(b"video")

    monkeypatch.setattr(common, "_download_full_stream", download)
    episode.download()
    assert options[0]["reconnect"] == 1
    assert ("reconnect_streamed" in options[0]) is streamed


def test_manual_hls_leaves_standard_byte_range_segments_to_ffmpeg(
    tmp_path, monkeypatch
):
    stream_url = "https://cdn.example/playlist.m3u8"
    playlist = (
        "#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-TARGETDURATION:2\n"
        "#EXTINF:2,\n#EXT-X-BYTERANGE:4@0\nasset.ts\n"
        "#EXTINF:2,\n#EXT-X-BYTERANGE:4\nasset.ts\n#EXT-X-ENDLIST\n"
    )

    def get(url, **kwargs):
        assert url == stream_url, "manual fetching must not request the whole asset"
        return SimpleNamespace(text=playlist, raise_for_status=lambda: None)

    commands = []
    monkeypatch.setattr(common.niquests, "Session", lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(
        common, "_download_full_stream_parallel", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(
        common,
        "_run_ffmpeg_with_progress",
        lambda node, **kwargs: commands.append(node),
    )
    output = tmp_path / "hls" / "episode.mkv"
    output.parent.mkdir()
    common._download_full_stream(stream_url, output, {}, {}, {}, "copy", "", "deu")

    [node] = commands
    args = ffmpeg.get_args(node)
    assert args[args.index("-i") + 1] == stream_url
    assert not list(output.parent.iterdir())


@pytest.mark.parametrize(
    "response", ["partial", "whole", "wrong offset", "oversize", "truncated"]
)
def test_manual_hls_fetches_exact_ranges_of_disguised_segments(
    tmp_path, monkeypatch, response
):
    stream_url = "https://cdn.example/playlist.m3u8"
    playlist = (
        "#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-TARGETDURATION:2\n"
        "#EXTINF:2,\n#EXT-X-BYTERANGE:4@2\nasset.jpg\n"
        "#EXTINF:2,\n#EXT-X-BYTERANGE:4\nasset.jpg\n#EXT-X-ENDLIST\n"
    )
    asset = b"__abcdefgh__"
    requests = []
    closed = []

    def get(url, headers, stream=False, **kwargs):
        if url == stream_url:
            return SimpleNamespace(text=playlist, raise_for_status=lambda: None)
        assert url == "https://cdn.example/asset.jpg"
        assert stream, "validate the response before consuming its body"
        requests.append(headers["Range"])
        start, end = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        body = asset[start : end + 1]
        content_range = f"bytes {start}-{end}/{len(asset)}"
        if response == "wrong offset":
            content_range = f"bytes 0-{end - start}/{len(asset)}"
        elif response == "oversize":
            body += b"extra"
        elif response == "truncated":
            body = body[:-1]

        def iter_content(**kwargs):
            assert response not in {"whole", "wrong offset"}, (
                "invalid response body was read"
            )
            yield body

        @contextmanager
        def session_response():
            try:
                yield SimpleNamespace(
                    status_code=200 if response == "whole" else 206,
                    headers={"Content-Range": content_range},
                    iter_content=iter_content,
                    raise_for_status=lambda: None,
                )
            finally:
                closed.append(url)

        return session_response()

    monkeypatch.setattr(common.niquests, "Session", lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(common.time, "sleep", lambda _: None)
    target = tmp_path / "out.ts"
    if response == "partial":
        assert common._download_hls_manual(stream_url, {}, target) == (target, None)
        assert requests == ["bytes=2-5", "bytes=6-9"]
        assert target.read_bytes() == b"abcdefgh"
    else:
        with pytest.raises(ValueError, match="Invalid HLS byte-range response"):
            common._download_hls_manual(stream_url, {}, target)
        assert requests == ["bytes=2-5", "bytes=2-5"]
        assert not target.exists()
    assert closed == ["https://cdn.example/asset.jpg"] * 2


def _standard_playlist(monkeypatch, stream_url):
    playlist = (
        "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n"
        "#EXTINF:2,\nseg1.ts\n#EXTINF:2,\nseg2.ts\n#EXT-X-ENDLIST\n"
    )

    def get(url, **kwargs):
        return SimpleNamespace(text=playlist, raise_for_status=lambda: None)

    monkeypatch.setattr(common.niquests, "Session", lambda: SimpleNamespace(get=get))


def test_standard_hls_is_fetched_in_parallel(tmp_path, monkeypatch):
    from aniworld_plus.models.common import hls

    stream_url = "https://cdn.example/master.m3u8"
    _standard_playlist(monkeypatch, stream_url)
    output = tmp_path / "episode.mkv"
    fetched = []

    def parallel(url, prefix, headers=None, preferred_audio_lang=None, label=""):
        fetched.append((url, preferred_audio_lang))
        video = prefix.with_suffix(".hls_video.ts")
        video.write_bytes(b"ts")
        return [video]

    assembled = []
    monkeypatch.setattr(hls, "download_hls_parallel", parallel)
    monkeypatch.setattr(
        common,
        "_assemble_local_hls",
        lambda video, audio, out, *args: (
            assembled.append(video) or out.write_bytes(b"m")
        ),
    )
    monkeypatch.setattr(
        common,
        "_run_ffmpeg_with_progress",
        lambda *a, **k: pytest.fail("FFmpeg must not read the stream itself"),
    )
    common._download_full_stream(stream_url, output, {}, {}, {}, "copy", "", "deu")
    assert fetched == [(stream_url, "deu")]
    assert output.read_bytes() == b"m"
    assert not list(tmp_path.glob("*.hls_video.ts"))  # temp segments cleaned up


@pytest.mark.parametrize("failure", ["unsupported", "network"])
def test_parallel_failure_falls_back_to_ffmpeg(tmp_path, monkeypatch, failure):
    from aniworld_plus.models.common import hls

    stream_url = "https://cdn.example/master.m3u8"
    _standard_playlist(monkeypatch, stream_url)

    def parallel(*args, **kwargs):
        if failure == "unsupported":
            raise hls.HLSUnsupported("encryption method SAMPLE-AES")
        raise ConnectionError("segment 12 timed out")

    commands = []
    monkeypatch.setattr(hls, "download_hls_parallel", parallel)
    monkeypatch.setattr(
        common, "_run_ffmpeg_with_progress", lambda node, **kw: commands.append(node)
    )
    common._download_full_stream(
        stream_url, tmp_path / "e.mkv", {}, {}, {}, "copy", "", "deu"
    )
    [node] = commands
    args = ffmpeg.get_args(node)
    assert args[args.index("-i") + 1] == stream_url


def test_cancel_during_parallel_fetch_is_not_swallowed(tmp_path, monkeypatch):
    from aniworld_plus.models.common import hls

    stream_url = "https://cdn.example/master.m3u8"
    _standard_playlist(monkeypatch, stream_url)

    def parallel(*args, **kwargs):
        raise common.DownloadCancelled("Download cancelled")

    monkeypatch.setattr(hls, "download_hls_parallel", parallel)
    with pytest.raises(common.DownloadCancelled):
        common._download_full_stream(
            stream_url, tmp_path / "e.mkv", {}, {}, {}, "copy", "", "deu"
        )


@pytest.mark.parametrize("master", [False, True])
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_parallel_hls_fetches_each_playlist_once(
    tmp_path, monkeypatch, master, newline
):
    root = "https://cdn.example/"
    playlists = {
        root + "video.m3u8": newline.join(
            ["#EXTM3U", "#EXTINF:2,", "a.ts", "#EXT-X-ENDLIST"]
        )
    }
    if master:
        playlists[root + "master.m3u8"] = (
            "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvideo.m3u8"
        )
    monkeypatch.setattr(hls, "_fetch_text", lambda url, headers: playlists.pop(url))
    monkeypatch.setattr(hls, "_fetch_bytes", lambda *_: b"segment")

    url = root + ("master.m3u8" if master else "video.m3u8")
    [video] = hls.download_hls_parallel(url, tmp_path / "out")
    assert video.read_bytes() == b"segment"
    assert not playlists


def test_parallel_hls_still_rejects_playlists_without_endlist(tmp_path, monkeypatch):
    monkeypatch.setattr(hls, "_fetch_text", lambda *_: "#EXTM3U\n#EXTINF:2,\na.ts\n")
    with pytest.raises(hls.HLSUnsupported, match="ENDLIST"):
        hls.download_hls_parallel("https://cdn.example/movie.m3u8", tmp_path / "out")


def test_parallel_hls_refreshes_a_playlist_that_was_still_growing(
    tmp_path, monkeypatch
):
    partial = "#EXTM3U\n#EXTINF:2,\na.ts\n"
    complete = partial + "#EXTINF:2,\nb.ts\n#EXT-X-ENDLIST\n"
    monkeypatch.setattr(hls, "_fetch_text", Mock(side_effect=[partial, complete]))
    monkeypatch.setattr(
        hls, "_fetch_bytes", lambda url, _: url.rsplit("/", 1)[1].encode()
    )
    [video] = hls.download_hls_parallel(
        "https://cdn.example/movie.m3u8", tmp_path / "out"
    )
    assert video.read_bytes() == b"a.tsb.ts"


class _Clock:
    """Stands in for time: every wait passes at once."""

    def __init__(self, monkeypatch):
        self.now = 1000.0
        monkeypatch.setattr(hls.time, "monotonic", lambda: self.now)
        monkeypatch.setattr(hls.time, "sleep", self.advance)
        monkeypatch.setattr(
            hls.threading.Condition, "wait", lambda _self, t=None: self.advance(t)
        )
        monkeypatch.setattr(hls, "_throttles", {})

    def advance(self, seconds):
        self.now += seconds


def _answer(status, body=b"data", headers=None):
    def raise_for_status():
        if status >= 400:
            raise RuntimeError(f"{status} Client Error")

    return SimpleNamespace(
        status_code=status,
        content=body,
        headers=headers or {},
        raise_for_status=raise_for_status,
    )


def _answers(monkeypatch, get):
    monkeypatch.setattr(hls, "_session", lambda: SimpleNamespace(get=get))


def test_a_throttled_segment_waits_instead_of_failing(monkeypatch):
    clock = _Clock(monkeypatch)
    get = Mock(side_effect=[_answer(429)] * 5 + [_answer(200)])
    _answers(monkeypatch, get)

    assert hls._fetch_bytes("https://cdn.example/1.ts", {}) == b"data"
    assert get.call_count == 6
    assert clock.now - 1000 >= 5 + 10 + 20 + 40 + 60


def test_retry_after_sets_the_pause_and_the_host_gets_fewer_requests(monkeypatch):
    clock = _Clock(monkeypatch)
    _answers(
        monkeypatch,
        Mock(side_effect=[_answer(429, headers={"Retry-After": "7"}), _answer(200)]),
    )

    hls._fetch_bytes("https://cdn.example/1.ts", {})

    assert 7 <= clock.now - 1000 < 9
    assert hls._throttle_for("https://cdn.example/2.ts")._limit == 1
    assert hls._throttle_for("https://other.example/2.ts")._limit > 1


def test_a_host_that_never_relents_ends_the_download(monkeypatch):
    clock = _Clock(monkeypatch)
    _answers(monkeypatch, lambda *_a, **_k: _answer(429))

    with pytest.raises(RuntimeError, match="429"):
        hls._fetch_bytes("https://cdn.example/1.ts", {})
    assert clock.now - 1000 <= hls.THROTTLE_PATIENCE + hls.THROTTLE_MAX_DELAY + 1


def test_other_errors_still_fail_after_three_attempts(monkeypatch):
    _Clock(monkeypatch)
    get = Mock(return_value=_answer(404))
    _answers(monkeypatch, get)

    with pytest.raises(RuntimeError, match="404"):
        hls._fetch_bytes("https://cdn.example/1.ts", {})
    assert get.call_count == hls.SEGMENT_RETRIES


def test_a_cancel_ends_the_wait_for_a_throttled_host(monkeypatch):
    _Clock(monkeypatch)
    _answers(monkeypatch, lambda *_a, **_k: _answer(429))
    checks = iter([None, None, None])

    def check():
        if next(checks, "stop") == "stop":
            raise common.DownloadCancelled("Download cancelled")

    monkeypatch.setattr(hls._thread_local, "check_cancelled", check, raising=False)
    with pytest.raises(common.DownloadCancelled):
        hls._fetch_bytes("https://cdn.example/1.ts", {})


def _disguised(monkeypatch, count, answer):
    """A playlist of .js segments whose bodies come from ``answer(name)``."""
    names = [f"s{number:03d}.js" for number in range(count)]
    playlist = "#EXTM3U\n" + "".join(f"#EXTINF:2,\n{n}\n" for n in names)

    def get(url, **_):
        name = url.rsplit("/", 1)[-1]
        if name.endswith(".m3u8"):
            return SimpleNamespace(text=playlist, raise_for_status=lambda: None)
        return answer(name)

    monkeypatch.setattr(hls, "_throttles", {})
    monkeypatch.setattr(common.niquests, "Session", lambda: SimpleNamespace(get=get))
    return names


def _body(content, status=200, headers=None):
    def raise_for_status():
        if status >= 400:
            raise RuntimeError(f"{status}")

    return SimpleNamespace(
        status_code=status,
        headers=headers or {},
        content=content,
        raise_for_status=raise_for_status,
    )


def test_disguised_segments_load_side_by_side_and_stay_in_order(tmp_path, monkeypatch):
    import threading
    import time

    monkeypatch.setenv("ANIWORLD_HLS_CONCURRENCY", "4")
    lock, running, most = threading.Lock(), [0], [0]

    def answer(name):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        # the first of each group is the slowest, so order has to be kept
        time.sleep(0.03 if int(name[1:4]) % 4 == 0 else 0.005)
        with lock:
            running[0] -= 1
        return _body(name.encode())

    names = _disguised(monkeypatch, 20, answer)
    target = tmp_path / "out.ts"
    common._download_hls_manual("https://cdn.example/v.m3u8", {}, target)
    assert target.read_bytes() == "".join(names).encode()
    assert 1 < most[0] <= 4


def test_a_throttled_disguised_segment_waits_instead_of_failing(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIWORLD_HLS_CONCURRENCY", "2")
    monkeypatch.setattr(hls, "THROTTLE_MAX_DELAY", 0.05)
    refusals = {"s001.js": 4}

    def answer(name):
        if refusals.get(name):
            refusals[name] -= 1
            return _body(b"", status=429)
        return _body(b"x")

    _disguised(monkeypatch, 5, answer)
    target = tmp_path / "out.ts"
    common._download_hls_manual("https://cdn.example/v.m3u8", {}, target)
    assert target.read_bytes() == b"xxxxx"
    assert refusals["s001.js"] == 0


def test_cancelling_stops_the_side_by_side_download(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIWORLD_HLS_CONCURRENCY", "3")
    asked = []
    _disguised(monkeypatch, 200, lambda name: asked.append(name) or _body(b"x"))
    monkeypatch.setattr(common, "_force_cancel_requested", lambda *a: len(asked) > 5)
    target = tmp_path / "out.ts"
    with pytest.raises(common.DownloadCancelled):
        common._download_hls_manual("https://cdn.example/v.m3u8", {}, target)
    assert len(asked) < 40
    assert not target.exists()


def _segment(monkeypatch, status_of, hosts):
    """Fetch one segment; returns (hosts asked, seconds waited, result)."""
    clock = _Clock(monkeypatch)
    asked = []

    def get(url, **_):
        host = url.split("/")[2]
        asked.append(host)
        return _answer(status_of(host))

    session = SimpleNamespace(get=get)

    def fetch():
        return common._fetch_hls_segment(session, "https://a.example/1.js", {}, hosts)

    return clock, asked, fetch


def test_a_refusing_mirror_is_left_for_the_next_one_at_once(monkeypatch):
    clock, asked, fetch = _segment(
        monkeypatch, lambda h: 503 if h == "a.example" else 200, ["b.example"]
    )
    assert [fetch() for _ in range(5)] == [b"data"] * 5
    assert clock.now - 1000 < 1
    # the pause it asked for is kept: later segments start with the good host
    assert asked.count("a.example") == 1


def test_when_every_mirror_refuses_the_wait_is_bounded(monkeypatch):
    clock, asked, fetch = _segment(monkeypatch, lambda h: 503, ["b.example"])
    with pytest.raises(Exception, match="503"):
        fetch()
    waited = clock.now - 1000
    limit = hls.THROTTLE_PATIENCE + 2 * hls.THROTTLE_MAX_DELAY + 5
    assert hls.THROTTLE_PATIENCE <= waited <= limit
    assert set(asked) == {"a.example", "b.example"}


def test_cancelling_ends_the_wait_without_side_by_side_loading(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIWORLD_HLS_CONCURRENCY", "1")
    asked = []
    _disguised(
        monkeypatch, 3, lambda name: asked.append(name) or _body(b"", status=503)
    )
    monkeypatch.setattr(common, "_force_cancel_requested", lambda *a: bool(asked))
    with pytest.raises(common.DownloadCancelled):
        common._download_hls_manual(
            "https://cdn.example/v.m3u8", {}, tmp_path / "out.ts"
        )
    assert len(asked) == 1
