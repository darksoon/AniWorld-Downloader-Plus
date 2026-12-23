"""Resolve the XFileSharing player used by moflix-stream.click."""

import json
import re
from urllib.parse import urlparse

from curl_cffi import requests

from ..common import unpack_js

_PACKED_PLAYER = re.compile(
    r"eval\(function\(p,a,c,k,e,d\).*?\}\('(?P<p>(?:\\.|[^'\\])*)',"
    r"\s*(?P<radix>\d+),\s*\d+,\s*'(?P<keywords>(?:\\.|[^'\\])*)'"
    r"\.split\('\|'\)\)\)",
    re.DOTALL,
)
_LINKS = re.compile(r"var\s+links\s*=\s*(\{[^}]+\})")


def _explain_missing_player(embed_url, path):
    """Say why the page has no packed player; always raises.

    In December 2026 the domain moved to another host, which does not know
    the old videos. It answers those with HTTP 200 and only a message.
    """
    code = path.rstrip("/").rsplit("/", 1)[-1]
    message = ""
    if code.isalnum():
        try:
            data = requests.get(
                f"https://moflix-stream.click/api/stream?s={code}",
                impersonate="chrome124",
                headers={"Referer": embed_url},
                timeout=20,
            ).json()
            message = str(data.get("message") or "").lower()
        except Exception:
            message = ""
    if "not found" in message:
        raise ValueError("Video not found: MoflixClick no longer has this file")
    raise ValueError("MoflixClick player data not found")


def get_direct_link_from_moflixclick(embed_url):
    parsed = urlparse(embed_url or "")
    if parsed.scheme != "https" or parsed.hostname != "moflix-stream.click":
        raise ValueError("Invalid MoflixClick embed URL")

    response = requests.get(embed_url, impersonate="chrome124", timeout=20)
    response.raise_for_status()
    match = _PACKED_PLAYER.search(response.text or "")
    if match is None:
        _explain_missing_player(embed_url, parsed.path)

    unpacked = unpack_js(
        match.group("p").replace("\\'", "'"),
        int(match.group("radix")),
        match.group("keywords").split("|"),
    )
    links_match = _LINKS.search(unpacked)
    if links_match is None:
        raise ValueError("MoflixClick stream links not found")
    links = json.loads(links_match.group(1))
    # The player itself tries hls4, then hls3, then hls2. Check each playlist
    # before returning it: an unreachable hls3 would otherwise leave the queue
    # at 0% through several 30-second download retries. The hls3 URL may end
    # in .txt even though its response is an HLS master playlist.
    last_error = None
    for key in ("hls4", "hls3", "hls2"):
        url = links.get(key)
        if isinstance(url, str) and urlparse(url).scheme == "https":
            try:
                playlist = requests.get(
                    url,
                    impersonate="chrome124",
                    headers={
                        "Referer": "https://moflix-stream.click/",
                        "Accept-Encoding": "identity",
                    },
                    timeout=8,
                )
                playlist.raise_for_status()
                if playlist.text.lstrip().startswith("#EXTM3U"):
                    return url
                last_error = ValueError(f"{key} did not return an HLS playlist")
            except Exception as exc:
                last_error = exc
    raise ValueError("MoflixClick has no reachable HLS playlist") from last_error
