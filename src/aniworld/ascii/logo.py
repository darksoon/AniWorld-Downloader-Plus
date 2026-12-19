"""The AniWorld-Downloader Plus logo for the terminal.

The brand mark is a 3x3 grid of tiles with the middle one missing, an arrow
dropping into the gap and a green "+" badge. In the terminal each tile is three
full blocks, the gap a dashed outline with the arrow in it:

    ███ ███ ███ +
    ▀▀▀ ▀▀▀ ▀▀▀
    ███ ┆↓┆ ███   AniWorld-Downloader Plus
    ▀▀▀ ╰┄╯ ▀▀▀   v5.8.4 · queue, library and history
    ███ ███ ███
    ▀▀▀ ▀▀▀ ▀▀▀

Nothing here imports rich, so the classic ``aniworldplus --help`` can print the
banner without paying for it. ``ui.banner()`` builds a rich Text from the same
rows.
"""

from __future__ import annotations

import os
import sys

WORDMARK = "AniWorld-Downloader"
WORDMARK_PLUS = "Plus"
TAGLINE = "queue, library and history from the terminal"

# Brand colours, see web/static/mf/variables.css and the logo SVG gradient.
COLORS = {
    "tile1": "#8b5cf6",
    "tile2": "#7c3aed",
    "tile3": "#5b21b6",
    "gap": "#a78bfa",
    "arrow": "#f0f0f8",
    "plus_fg": "#ffffff",
    "plus_bg": "#22c55e",
    "word": "#f0f0f8",
    "word_plus": "#a78bfa",
    "tag": "#9191b0",
}
BOLD = {"arrow", "plus_fg", "word", "word_plus"}

# (text, role) per piece; role None is plain spacing. Each tile is three
# columns by three half-block rows, so rows keep a visible gap like the SVG.
_T = "███"
_B = "▀▀▀"
_UNICODE_GRID = (
    ((_T, "tile1"), (" ", None), (_T, "tile1"), (" ", None), (_T, "tile1")),
    ((_B, "tile1"), (" ", None), (_B, "tile1"), (" ", None), (_B, "tile1")),
    (
        (_T, "tile2"),
        (" ", None),
        ("┆", "gap"),
        ("↓", "arrow"),
        ("┆", "gap"),
        (" ", None),
        (_T, "tile2"),
    ),
    ((_B, "tile2"), (" ", None), ("╰┄╯", "gap"), (" ", None), (_B, "tile2")),
    ((_T, "tile3"), (" ", None), (_T, "tile3"), (" ", None), (_T, "tile3")),
    ((_B, "tile3"), (" ", None), (_B, "tile3"), (" ", None), (_B, "tile3")),
)
_ASCII_GRID = (
    (("[#]", "tile1"), (" ", None), ("[#]", "tile1"), (" ", None), ("[#]", "tile1")),
    (("[#]", "tile2"), (" ", None), ("[v]", "gap"), (" ", None), ("[#]", "tile2")),
    (("[#]", "tile3"), (" ", None), ("[#]", "tile3"), (" ", None), ("[#]", "tile3")),
)


def supports_unicode(stream=None) -> bool:
    """True when the stream can print box and block characters."""
    stream = stream or sys.stdout
    encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
    return encoding in ("utf8", "utf8sig", "utf16", "utf32")


def color_enabled(stream=None) -> bool:
    """Colours only for a terminal, never with NO_COLOR or TERM=dumb."""
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        return stream.isatty()
    except (AttributeError, ValueError):
        return False


def rows(version: str | None = None, *, unicode: bool = True, tagline=TAGLINE):
    """The banner as rows of (text, role) pieces."""
    grid = _UNICODE_GRID if unicode else _ASCII_GRID
    plus = (" + ", "plus") if unicode else ("(+)", "plus")
    word = [(WORDMARK, "word"), (" ", None), (WORDMARK_PLUS, "word_plus")]
    details = []
    if version:
        details.append(f"v{version}")
    if tagline:
        details.append(tagline)
    dot = " · " if unicode else " - "
    tag = [(dot.join(details), "tag")] if details else []
    if unicode:
        right = [[plus], [], word, tag, [], []]
    else:
        right = [[plus], word, tag]

    out = []
    for index, pieces in enumerate(grid):
        line = [(" ", None), *pieces]
        extra = right[index]
        if extra:
            line.append((" " if index == 0 else "   ", None))
            line.extend(extra)
        out.append(line)
    return out


def _hex_rgb(value: str):
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _ansi_color(value: str, *, background=False, truecolor=True) -> str:
    r, g, b = _hex_rgb(value)
    if truecolor:
        return f"{48 if background else 38};2;{r};{g};{b}"
    # 6x6x6 cube of the 256-colour palette
    cube = 16 + 36 * round(r / 255 * 5) + 6 * round(g / 255 * 5) + round(b / 255 * 5)
    return f"{48 if background else 38};5;{cube}"


def _ansi_piece(text: str, role, truecolor: bool) -> str:
    if role is None:
        return text
    if role == "plus":
        codes = [
            "1",
            _ansi_color(COLORS["plus_fg"], truecolor=truecolor),
            _ansi_color(COLORS["plus_bg"], background=True, truecolor=truecolor),
        ]
    else:
        codes = [_ansi_color(COLORS[role], truecolor=truecolor)]
        if role in BOLD:
            codes.insert(0, "1")
    return f"\x1b[{';'.join(codes)}m{text}\x1b[0m"


def render(
    version: str | None = None,
    *,
    color: bool | None = None,
    unicode: bool | None = None,
    tagline=TAGLINE,
    stream=None,
) -> str:
    """The banner as a string with ANSI colours (or none), without rich."""
    stream = stream or sys.stdout
    if color is None:
        color = color_enabled(stream)
    if unicode is None:
        unicode = supports_unicode(stream)
    truecolor = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
    lines = []
    for line in rows(version, unicode=unicode, tagline=tagline):
        if color:
            lines.append("".join(_ansi_piece(t, r, truecolor) for t, r in line))
        else:
            lines.append("".join(t for t, _ in line).rstrip())
    return "\n".join(lines)


def print_banner(version: str | None = None, *, stream=None, **kwargs) -> None:
    stream = stream or sys.stdout
    print(render(version, stream=stream, **kwargs), file=stream, flush=True)


def rich_text(version: str | None = None, *, unicode: bool = True, tagline=TAGLINE):
    """The banner as a rich Text (imports rich, so only for the new commands)."""
    from rich.style import Style
    from rich.text import Text

    styles = {
        role: Style(color=value, bold=role in BOLD) for role, value in COLORS.items()
    }
    styles["plus"] = Style(
        color=COLORS["plus_fg"], bgcolor=COLORS["plus_bg"], bold=True
    )
    text = Text()
    for index, line in enumerate(rows(version, unicode=unicode, tagline=tagline)):
        if index:
            text.append("\n")
        for piece, role in line:
            text.append(piece, styles.get(role) if role else None)
    return text
