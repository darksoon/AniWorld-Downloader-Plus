"""FFmpeg input options for HLS and progressive streams."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import ffmpeg
import pytest

from aniworld_plus.models import AniworldEpisode
from aniworld_plus.models.common import common, hls


def test_manual_hls_reports_segment_progress_in_terminal(tmp_path, monkeypatch, capsys):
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
