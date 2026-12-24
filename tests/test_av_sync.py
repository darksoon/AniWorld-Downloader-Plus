"""Guards against sound and picture slipping apart."""

import subprocess
from types import SimpleNamespace

import pytest

from aniworld_plus.extractors.common import ProviderUnavailable
from aniworld_plus.models.common import common, hls
from aniworld_plus.web.error_explain import explain

HEAD = "#EXTM3U\n#EXT-X-VERSION:7\n"


def _response(**headers):
    return SimpleNamespace(headers={k.replace("_", "-"): v for k, v in headers.items()})


def test_a_segment_cut_short_is_refused():
    with pytest.raises(ValueError, match="truncated segment: 3 of 5"):
        hls.check_complete(_response(Content_Length="5"), b"abc")


@pytest.mark.parametrize(
    "response",
    [
        _response(Content_Length="3"),
        _response(Content_Length="2", Content_Encoding="gzip"),
        _response(Content_Length="nonsense"),
        _response(),
        SimpleNamespace(),
    ],
)
def test_a_complete_or_unknown_length_passes(response):
    hls.check_complete(response, b"abc")


def test_mpegts_splices_stay_with_the_fast_downloader():
    segments, init = hls._parse_media_playlist(
        HEAD
        + "#EXTINF:4,\na.ts\n#EXT-X-DISCONTINUITY\n#EXTINF:4,\nb.ts\n#EXT-X-ENDLIST",
        "https://h.example/p.m3u8",
    )
    assert len(segments) == 2 and init is None


def test_a_second_init_segment_is_left_to_ffmpeg():
    text = (
        HEAD + '#EXT-X-MAP:URI="a.mp4"\n#EXTINF:4,\na.m4s\n'
        '#EXT-X-MAP:URI="b.mp4"\n#EXTINF:4,\nb.m4s\n#EXT-X-ENDLIST'
    )
    with pytest.raises(hls.HLSUnsupported, match="init segment"):
        hls._parse_media_playlist(text, "https://h.example/p.m3u8")


def test_spliced_mp4_is_left_to_ffmpeg():
    text = (
        HEAD + '#EXT-X-MAP:URI="a.mp4"\n#EXTINF:4,\na.m4s\n#EXT-X-DISCONTINUITY\n'
        '#EXT-X-MAP:URI="a.mp4"\n#EXTINF:4,\nb.m4s\n#EXT-X-ENDLIST'
    )
    with pytest.raises(hls.HLSUnsupported, match="splices"):
        hls._parse_media_playlist(text, "https://h.example/p.m3u8")


def _times(monkeypatch, **values):
    monkeypatch.setattr(
        common, "_media_time", lambda path, field: values.get(f"{path}_{field}")
    )


@pytest.mark.parametrize(
    ("video", "audio", "offset"),
    [(1.4, 1.65, 0.25), (1.65, 1.4, -0.25), (10.0, 0.0, 0.0), (None, 1.0, 0.0)],
)
def test_offset_between_two_parts_of_a_stream(monkeypatch, video, audio, offset):
    _times(monkeypatch, v_start_time=video, a_start_time=audio)
    assert common._start_offset("v", "a") == pytest.approx(offset)


@pytest.mark.parametrize(("have", "new"), [(1440.0, 1444.0), (None, 9.0), (9.0, None)])
def test_same_cut_or_unknown_length_is_added(monkeypatch, have, new):
    _times(monkeypatch, v_duration=have, a_duration=new)
    common._check_same_cut("v", "a")


def test_a_different_cut_is_refused_and_explained(monkeypatch):
    _times(monkeypatch, v_duration=1440.0, a_duration=1470.0)
    with pytest.raises(ProviderUnavailable, match="30s longer") as caught:
        common._check_same_cut("v", "a")
    assert "cut_differs" in str(explain(str(caught.value)))


def _first_sound(path):
    out = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "a"),
            *("-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return float(out.split()[0].strip(","))


def test_a_separate_audio_track_keeps_its_place(tmp_path):
    video, audio, out = (tmp_path / n for n in ("v.ts", "a.ts", "out.mkv"))
    make = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i"]
    try:
        subprocess.run(
            [*make, "color=s=64x64:d=2", "-output_ts_offset", "5", str(video)],
            check=True,
        )
        subprocess.run(
            [*make, "sine=d=2", "-c:a", "mp2", "-output_ts_offset", "5.5", str(audio)],
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        pytest.skip("needs FFmpeg")
    common.ffmpeg.output(
        *common._local_hls_inputs(video, audio), str(out), c="copy"
    ).run(quiet=True)
    assert _first_sound(out) == pytest.approx(0.5, abs=0.1)
