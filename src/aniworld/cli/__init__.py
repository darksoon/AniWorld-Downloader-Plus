"""The ``aniworld <command>`` tree: queue, library, history and friends.

Most commands are a thin client for the running web UI, so a download started
here goes through the same queue, pause window, disk guard and history as one
started in the browser. ``__main__`` hands argv over when its first word is one
of SUBCOMMANDS; anything else stays with the classic CLI.

Keep this module free of heavy imports, the classic path imports it too.
"""

from __future__ import annotations

SUBCOMMANDS = (
    "queue",
    "library",
    "history",
    "autosync",
    "search",
    "doctor",
    "config",
    "version",
    "completion",
)

# Options of the new tree that may come before the command word.
GLOBAL_FLAGS = ("--json", "--no-color", "--plain", "--yes", "-y")
GLOBAL_VALUE_OPTIONS = ("--server", "--api-key")


def find_command(argv) -> int | None:
    """Index of the subcommand word in argv (without the program name), or None.

    Only the new tree's own global options may come before it, so a classic
    call like ``aniworld -a Watch URL`` is never taken for a subcommand.
    """
    index = 0
    while index < len(argv):
        word = argv[index]
        if word in SUBCOMMANDS:
            return index
        if word in GLOBAL_FLAGS:
            index += 1
            continue
        if word in GLOBAL_VALUE_OPTIONS:
            index += 2
            continue
        if any(word.startswith(f"{opt}=") for opt in GLOBAL_VALUE_OPTIONS):
            index += 1
            continue
        return None
    return None


def main(argv) -> int:
    from .commands import run

    return run(list(argv))
