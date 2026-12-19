"""One place for how the new commands look, built on rich.

Three output modes:

* ``rich``  a terminal: brand colours, chips, bars, unicode
* ``plain`` piped, NO_COLOR, TERM=dumb or --plain: no colours, ASCII bars and
  chips in brackets, so grep and less see clean text
* ``json``  --json: only machine output on stdout, nothing styled

rich is imported on first use, never at import time, so loading this module
costs nothing on the classic path. The helpers that format numbers and times
are plain functions without rich.
"""

from __future__ import annotations

import json
import math
import os
import sys
from datetime import UTC, datetime

# ---------------------------------------------------------------------------
# Brand
# ---------------------------------------------------------------------------
BRAND = "#7c3aed"
BRAND_LIGHT = "#a78bfa"
OK = "#22c55e"
WARN = "#f59e0b"
ERROR = "#ef4444"
INFO = "#3b82f6"
TEXT = "#f0f0f8"
MUTED = "#9191b0"
FAINT = "#55556a"
TRACK = "#2a2a40"

THEME = {
    "brand": f"bold {BRAND_LIGHT}",
    "brand.dim": BRAND,
    "title": f"bold {TEXT}",
    "muted": MUTED,
    "faint": FAINT,
    "ok": OK,
    "warn": WARN,
    "error": ERROR,
    "info": INFO,
    "head": f"bold {BRAND_LIGHT}",
    "key": BRAND_LIGHT,
    "hint": MUTED,
    "cmd": f"{BRAND_LIGHT}",
}

# status -> (glyph, ascii glyph, colour). Labels are the status names.
CHIPS = {
    "complete": ("✓", "+", OK),
    "done": ("✓", "+", OK),
    "ok": ("✓", "+", OK),
    "completed": ("✓", "+", OK),
    "up-to-date": ("✓", "+", OK),
    "queued-ok": ("✓", "+", OK),
    "missing": ("◌", "o", WARN),
    "incomplete": ("◌", "o", WARN),
    "pending": ("…", ".", WARN),
    "partial": ("◐", "~", WARN),
    "parked": ("‖", "=", WARN),
    "retry": ("↻", "r", WARN),
    "waiting": ("…", ".", WARN),
    "warn": ("!", "!", WARN),
    "paused": ("‖", "=", WARN),
    "broken": ("✗", "x", ERROR),
    "failed": ("✗", "x", ERROR),
    "error": ("✗", "x", ERROR),
    "fail": ("✗", "x", ERROR),
    "duplicate": ("⧉", "d", WARN),
    "running": ("●", "*", BRAND_LIGHT),
    "active": ("●", "*", BRAND_LIGHT),
    "would-queue": ("↓", "v", BRAND_LIGHT),
    "queued": ("○", "o", MUTED),
    "present": ("=", "=", MUTED),
    "cancelled": ("–", "-", MUTED),
    "skipped": ("–", "-", MUTED),
    "unmatched": ("?", "?", MUTED),
    "no-match": ("?", "?", MUTED),
    "search-failed": ("?", "?", WARN),
    "off": ("○", "o", MUTED),
    "on": ("●", "*", OK),
    "info": ("i", "i", INFO),
}


def _mix(color: str, base: str = "#13131e", amount: float = 0.22) -> str:
    """color laid over base at amount opacity, like the web UI's tinted pills."""
    c = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(base[i : i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(b[i] + (c[i] - b[i]) * amount) for i in range(3)]
    return "#" + "".join(f"{v:02x}" for v in mixed)


# ---------------------------------------------------------------------------
# Plain formatting helpers (no rich)
# ---------------------------------------------------------------------------
def size(value) -> str:
    """Bytes as a short human size: 812 KB, 412 MB, 1.2 GB."""
    if value is None:
        return "–"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "–"
    if value < 1024:
        return f"{int(value)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            if value >= 100 or unit in ("KB", "MB"):
                return f"{value:.0f} {unit}"
            return f"{value:.1f} {unit}"
    return f"{value:.1f} TB"  # pragma: no cover


def rate(bytes_per_second) -> str:
    if not bytes_per_second:
        return "–"
    mb = float(bytes_per_second) / 1024**2
    return f"{mb:.1f} MB/s" if mb < 100 else f"{mb:.0f} MB/s"


def duration(seconds) -> str:
    """45 s, 3 min 12 s, 12 min, 1 h 06 min."""
    if seconds is None:
        return "–"
    try:
        s = max(0, round(float(seconds)))
    except (TypeError, ValueError):
        return "–"
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    if m < 10:
        return f"{m} min {s} s" if s else f"{m} min"
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    if h < 48:
        return f"{h} h {m:02d} min"
    return f"{h // 24} d {h % 24} h"


def parse_time(value):
    """An aware datetime from an ISO string or epoch seconds; None if unknown.

    The database stores naive UTC (SQLite CURRENT_TIMESTAMP), so a naive value
    is read as UTC.
    """
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), UTC)
        except (OverflowError, OSError, ValueError):
            return None
    else:
        text = str(value).strip().replace("Z", "+00:00")
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment


def ago(value, now=None) -> str:
    """'just now', '4 min ago', '2 h ago', 'yesterday', 'in 5 min', or a date."""
    moment = parse_time(value)
    if moment is None:
        return "–"
    now = now or datetime.now(UTC)
    delta = (now - moment).total_seconds()
    future = delta < 0
    seconds = abs(delta)
    if seconds < 45:
        return "just now" if not future else "in a moment"
    if seconds < 3600:
        text = f"{max(1, round(seconds / 60))} min"
    elif seconds < 86400:
        text = f"{round(seconds / 3600)} h"
    elif seconds < 2 * 86400 and not future:
        return "yesterday"
    elif seconds < 30 * 86400:
        text = f"{round(seconds / 86400)} d"
    else:
        return moment.astimezone().strftime("%Y-%m-%d")
    return f"in {text}" if future else f"{text} ago"


def local_time(value, fmt="%Y-%m-%d %H:%M") -> str:
    moment = parse_time(value)
    return moment.astimezone().strftime(fmt) if moment else "–"


def plural(count, word, words=None) -> str:
    return f"{count} {word if count == 1 else (words or word + 's')}"


# C0 controls except tab and newline, DEL and the C1 range: server data must
# not move the cursor, change colours or retitle the terminal.
_CONTROL = {c: None for c in (*range(0x09), *range(0x0B, 0x20), *range(0x7F, 0xA0))}
_CONTROL[0x0A] = 0x0A


def clean(value) -> str:
    """Text without control characters (tab and newline stay)."""
    return str(value).translate(_CONTROL)


# Decoration glyphs and their ASCII stand-ins, for --plain and terminals
# that cannot show them. Letters (titles with accents, kana) are left alone.
ASCII_GLYPHS = str.maketrans(
    {
        "·": "-",
        "…": "...",
        "–": "-",
        "—": "-",
        "×": "x",
        "→": "->",
        "›": ">",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "•": "*",
        "✓": "+",
        "✗": "x",
        "◌": "o",
        "◐": "~",
        "‖": "=",
        "↻": "r",
        "⧉": "d",
        "●": "*",
        "○": "o",
        "↓": "v",
        "━": "-",
        "╸": "-",
        "▍": "|",
        "█": "#",
    }
)


class _AsciiWriter:
    """A stream wrapper that swaps decoration glyphs for ASCII on write."""

    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        return self._stream.write(text.translate(ASCII_GLYPHS))

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _clean_table_class():
    from rich.table import Table

    class CleanTable(Table):
        """A rich table that strips control characters from text cells."""

        def add_row(self, *renderables, **kwargs):
            return super().add_row(
                *(clean(r) if isinstance(r, str) else r for r in renderables),
                **kwargs,
            )

    return CleanTable


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def _env_width():
    try:
        return int(os.environ.get("COLUMNS", "")) or None
    except ValueError:
        return None


class Output:
    """Where and how a command prints. One per command run."""

    def __init__(
        self,
        *,
        json_mode=False,
        plain=None,
        no_color=False,
        file=None,
        err_file=None,
        width=None,
        record=False,
        force_terminal=None,
    ):
        self.file = file or sys.stdout
        self.err_file = err_file or sys.stderr
        self.json_mode = json_mode
        self.record = record
        self.force_terminal = force_terminal
        self.width = width or _env_width()
        no_color = no_color or bool(os.environ.get("NO_COLOR"))
        explicit_plain = plain is True
        if plain is None:
            plain = not self._is_terminal() or os.environ.get("TERM") == "dumb"
        self.plain = bool(plain)
        self.color = not (self.plain or no_color)
        # --plain means ASCII; otherwise unicode as far as the stream can show it
        self.unicode = not explicit_plain and _encoding_ok(self.file)
        self._console = None
        self._err_console = None

    def _is_terminal(self):
        if self.force_terminal is not None:
            return self.force_terminal
        if os.environ.get("FORCE_COLOR"):
            return True
        try:
            return self.file.isatty()
        except (AttributeError, ValueError):
            return False

    @property
    def mode(self) -> str:
        if self.json_mode:
            return "json"
        return "plain" if self.plain else "rich"

    @property
    def interactive(self) -> bool:
        return self.mode == "rich"

    @property
    def animate(self) -> bool:
        """Spinners and live views: only on a real terminal, never when recording."""
        return self.interactive and not self.record

    # -- consoles -----------------------------------------------------------
    def _make_console(self, file):
        from rich.console import Console
        from rich.theme import Theme

        width = self.width
        if self.plain and not width:
            width = 120
        if not self.unicode:
            file = _AsciiWriter(file)
        console = Console(
            file=file,
            theme=Theme(THEME),
            width=width,
            no_color=not self.color,
            color_system="truecolor" if self.color else None,
            force_terminal=True if (self.color and not self.plain) else None,
            highlight=False,
            emoji=False,
            soft_wrap=False,
            record=self.record,
            legacy_windows=False,
        )
        # rich exits 1 on a closed pipe; let the command decide (| head is fine)
        console.on_broken_pipe = _raise_broken_pipe
        return console

    @property
    def console(self):
        if self._console is None:
            self._console = self._make_console(self.file)
        return self._console

    @property
    def err_console(self):
        if self._err_console is None:
            self._err_console = self._make_console(self.err_file)
        return self._err_console

    # -- printing -----------------------------------------------------------
    def print(self, *renderables, **kwargs):
        if self.json_mode:
            return
        self.console.print(*renderables, **kwargs)

    def line(self):
        self.print("")

    def json(self, data):
        text = json.dumps(data, indent=2, ensure_ascii=False, default=str)
        print(text, file=self.file, flush=True)

    def _message(self, glyph, ascii_glyph, style, text, hint=None, *, err=True):
        from rich.text import Text

        console = self.err_console if err else self.console
        line = Text()
        line.append((glyph if self.unicode else ascii_glyph) + " ", style=style)
        line.append(clean(text))
        console.print(line)
        if hint:
            console.print(Text("  " + clean(hint), style="hint"))

    def error(self, text, hint=None):
        """Errors go to stderr; in --json mode as {"ok": false, "error": ...} on stdout."""
        if self.json_mode:
            payload = {"ok": False, "error": text}
            if hint:
                payload["hint"] = hint
            self.json(payload)
            return
        self._message("✗", "x", "error", text, hint)

    def warn(self, text, hint=None):
        if self.json_mode:
            print(f"warning: {clean(text)}", file=self.err_file)
            return
        self._message("!", "!", "warn", text, hint)

    def success(self, text, hint=None):
        if self.json_mode:
            return
        self._message("✓", "+", "ok", text, hint, err=False)

    def info(self, text, hint=None):
        if self.json_mode:
            return
        self._message("›", ">", "brand", text, hint, err=False)

    def hint(self, text):
        if self.json_mode or self.plain:
            return
        from rich.text import Text

        self.console.print(Text(text, style="hint"))

    # -- building blocks ----------------------------------------------------
    def chip(self, status, label=None):
        """A status pill: coloured on a tinted background, [label] when plain."""
        from rich.text import Text

        key = str(status or "").lower()
        glyph, _, color = CHIPS.get(key, ("•", "*", MUTED))
        label = clean(label or key or "?")
        if not self.color:
            return Text(f"[{label}]")
        return Text(
            f" {glyph} {label} ",
            style=f"bold {color} on {_mix(color)}",
        )

    def dot(self, status):
        """Just the coloured glyph of a status."""
        from rich.text import Text

        glyph, ascii_glyph, color = CHIPS.get(str(status).lower(), ("•", "*", MUTED))
        if not self.unicode:
            return Text(ascii_glyph)
        return Text(glyph, style=color if self.color else "")

    def bar(self, fraction, width=24, *, color=None, track=True):
        """A thin progress bar ━━━━╸━━━ (#####----- when plain)."""
        from rich.text import Text

        fraction = 0.0 if fraction is None else max(0.0, min(1.0, float(fraction)))
        if not self.unicode or not self.color:
            filled = round(fraction * width)
            return Text("#" * filled + "-" * (width - filled))
        color = color or (OK if fraction >= 1 else BRAND_LIGHT)
        cells = fraction * width
        full = int(cells)
        text = Text()
        text.append("━" * full, style=color)
        rest = width - full
        if rest and cells - full >= 0.5:
            text.append("╸", style=color)
            rest -= 1
        if rest and track:
            text.append("━" * rest, style=TRACK)
        elif rest:
            text.append(" " * rest)
        return text

    def block_bar(self, fraction, width=30, *, color=None, empty=" "):
        """A solid bar with eighth blocks, for charts."""
        from rich.text import Text

        fraction = 0.0 if fraction is None else max(0.0, min(1.0, float(fraction)))
        if not self.unicode or not self.color:
            filled = round(fraction * width)
            return Text("#" * filled + empty * (width - filled))
        eighths = round(fraction * width * 8)
        full, part = divmod(eighths, 8)
        text = Text("█" * full, style=color or BRAND_LIGHT)
        if part:
            text.append(" ▏▎▍▌▋▊▉"[part], style=color or BRAND_LIGHT)
        pad = width - full - (1 if part else 0)
        if pad > 0:
            text.append(empty * pad)
        return text

    def table(self, *columns, title=None, show_header=True, expand=False, **kwargs):
        """A table in the house style: no outer box, a brand coloured header."""
        from rich import box

        table = _clean_table_class()(
            title=title,
            title_justify="left",
            title_style="head",
            show_header=show_header,
            header_style="bold " + MUTED if self.color else "",
            box=box.SIMPLE_HEAD if self.unicode else box.ASCII2,
            show_edge=False,
            pad_edge=False,
            expand=expand,
            padding=(0, 1),
            **kwargs,
        )
        if not self.color:
            table.box = None if self.plain else table.box
        for column in columns:
            if isinstance(column, str):
                table.add_column(column)
            else:
                name, options = column
                table.add_column(name, **options)
        return table

    def grid(self, *columns, padding=(0, 1), expand=False):
        grid = _clean_table_class().grid(padding=padding, expand=expand)
        for column in columns:
            grid.add_column(**(column or {}))
        return grid

    def heading(self, text, count=None, *, style="head", note=None):
        """A section heading: DOWNLOADING  3"""
        from rich.text import Text

        line = Text()
        if self.unicode and self.color:
            line.append("▍", style=BRAND)
        text = clean(text)
        line.append(text.upper() if self.color else text, style=style)
        if count is not None:
            line.append(f"  {count}", style="muted")
        if note:
            line.append(f"  {note}", style="faint")
        return line

    def panel(self, body, title=None, *, subtitle=None, border=None):
        from rich import box
        from rich.panel import Panel

        if self.plain:
            from rich.console import Group
            from rich.text import Text

            parts = [Text(title)] if title else []
            parts.append(body)
            return Group(*parts)
        return Panel(
            body,
            title=title,
            title_align="left",
            subtitle=subtitle,
            subtitle_align="right",
            border_style=border or BRAND,
            box=box.ROUNDED if self.unicode else box.ASCII,
            padding=(0, 1),
            expand=False,
        )

    def kv(self, rows):
        """Aligned key/value lines."""
        grid = self.grid({"style": "muted", "no_wrap": True}, {"overflow": "fold"})
        for key, value in rows:
            grid.add_row(key, value)
        return grid

    def cmd(self, text):
        """A command the user can run next, styled like a link."""
        from rich.text import Text

        return Text(clean(text), style="cmd")

    def text(self, *parts):
        """Text from (string, style) pairs or plain strings."""
        from rich.text import Text

        out = Text()
        for part in parts:
            if part is None:
                continue
            if isinstance(part, tuple):
                out.append(clean(part[0]), style=part[1] if self.color else "")
            elif isinstance(part, Text):
                out.append_text(part)
            else:
                out.append(clean(part))
        return out

    def sep(self):
        return (" · " if self.unicode else " - ", "faint")

    def banner(self, version=None, tagline=None):
        """The logo and wordmark."""
        from ..ascii import logo

        if self.json_mode:
            return
        kwargs = {} if tagline is None else {"tagline": tagline}
        if self.color:
            self.console.print(logo.rich_text(version, unicode=self.unicode, **kwargs))
        else:
            self.console.print(
                logo.render(version, color=False, unicode=self.unicode, **kwargs),
                markup=False,
            )

    # -- interaction --------------------------------------------------------
    def confirm(self, question, *, default=False) -> bool:
        """Ask y/N on the terminal. False without a terminal (use --yes)."""
        if not _stdin_is_tty():
            return False
        suffix = " [Y/n] " if default else " [y/N] "
        try:
            self.err_console.print(question + suffix, end="", markup=False)
            answer = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            self.err_console.print()
            return False
        if not answer:
            return default
        return answer in ("y", "yes", "j", "ja")


def _raise_broken_pipe():
    raise BrokenPipeError


def _stdin_is_tty():
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def _encoding_ok(stream):
    encoding = getattr(stream, "encoding", None)
    if encoding is None:  # an in-memory text stream holds any character
        return True
    return str(encoding).lower().replace("-", "").startswith("utf")


def banner(output: Output | None = None, version=None):
    """Print the banner (module level shortcut for callers outside a command)."""
    from .versioninfo import local_version

    output = output or Output()
    output.banner(version or local_version() or None)


def percent(part, whole):
    if not whole:
        return None
    value = part / whole * 100
    return 0 if math.isnan(value) else value
