"""Read Uqload's HLS stream from its packed player setup."""

import re
from urllib.parse import urlsplit

try:
    from ...config import GLOBAL_SESSION, PROVIDER_HEADERS_D
    from ..common import unpack_js
except ImportError:
    from aniworld_plus.config import GLOBAL_SESSION, PROVIDER_HEADERS_D
    from aniworld_plus.extractors.common import unpack_js

_HOST = "uqload.vc"
_EMBED_PATH = re.compile(r"/embed-[a-z0-9]+\.html", re.IGNORECASE)
_PACKED = re.compile(
    r"\}\('(?P<code>(?:\\.|[^'\\])*)',(?P<radix>\d+),\d+,"
    r"'(?P<words>[^']*)'\.split\('\|'\)",
    re.DOTALL,
)
_SOURCE = re.compile(r"""\bsources\s*:\s*\[\s*\{\s*file\s*:\s*["']([^"']+)["']""")


def get_direct_link_from_uqload(embed_url, headers=None):
    parsed = urlsplit(embed_url or "")
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != _HOST
        or not _EMBED_PATH.fullmatch(parsed.path)
    ):
        raise ValueError("Invalid Uqload embed URL")

    response = GLOBAL_SESSION.get(
        embed_url,
        headers=headers or PROVIDER_HEADERS_D["Uqload"],
        timeout=20,
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError("Uqload redirected the player page")

    for packed in _PACKED.finditer(response.text or ""):
        source = _SOURCE.search(
            unpack_js(packed["code"], int(packed["radix"]), packed["words"].split("|"))
        )
        if source:
            break
    else:
        raise ValueError("Uqload player source not found; the video may be gone")

    stream = urlsplit(source[1])
    if stream.scheme != "https" or not stream.netloc.lower().endswith(f".{_HOST}"):
        raise ValueError("Uqload did not return a usable stream URL")
    return source[1]


def get_preview_image_link_from_uqload(embed_url, headers=None):
    raise NotImplementedError(
        "get_preview_image_link_from_uqload is not implemented yet."
    )
