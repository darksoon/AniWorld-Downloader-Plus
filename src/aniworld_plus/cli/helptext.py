"""The command overview appended to the classic ``aniworldplus --help``.

Plain strings and ANSI codes only: importing rich here would slow down every
``aniworldplus --help``.
"""

from __future__ import annotations

import sys

COMMANDS = (
    ("queue", "show the download queue, add URLs, pause, retry, cancel"),
    ("library", "check the library for gaps, list missing episodes, file health"),
    ("history", "finished downloads and statistics with a chart per day"),
    ("autosync", "AutoSync status, run it now or preview the next run"),
    ("search", "search a site for a title (no web UI needed)"),
    ("doctor", "check ffmpeg, Chromium, disks, config and the web UI"),
    ("config", "show, get and set values in the .env"),
    ("version", "show the version, --check compares with the latest release"),
    ("completion", "print a bash or zsh completion script"),
)

EXAMPLES = (
    "aniworldplus queue --watch",
    "aniworldplus queue add https://aniworld.to/anime/stream/frieren-beyond-journeys-end",
    "aniworldplus library check --wait",
    "aniworldplus history stats --range month",
)


def _style(text, code, color):
    return f"\x1b[{code}m{text}\x1b[0m" if color else text


def overview(color: bool = False) -> str:
    head = _style("Commands", "1", color)
    lines = [
        "",
        f"{head} (talk to the running web UI: --server URL or ANIWORLD_SERVER,",
        "default http://127.0.0.1:8080; --api-key or ANIWORLD_API_KEY):",
    ]
    width = max(len(name) for name, _ in COMMANDS)
    for name, text in COMMANDS:
        lines.append(f"  {_style(name.ljust(width), '1;38;5;141', color)}  {text}")
    lines.append("")
    lines.append(
        'Every command takes --json. Run "aniworldplus <command> --help" for details,'
    )
    lines.append("for example:")
    for example in EXAMPLES:
        lines.append(f"  {_style(example, '38;5;145', color)}")
    return "\n".join(lines)


def print_overview(stream=None) -> None:
    from ..ascii.logo import color_enabled

    stream = stream or sys.stdout
    print(overview(color_enabled(stream)), file=stream, flush=True)
