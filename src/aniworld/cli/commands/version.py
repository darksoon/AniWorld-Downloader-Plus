"""aniworld version"""

from __future__ import annotations

import platform

from . import EXIT_OK, EXIT_PROBLEM


def register(add, common):
    p = add(
        "version",
        "show the version",
        description="Show the version. --check compares it with the latest "
        "release of AniWorld-Downloader Plus on GitHub (exit 1 when older).",
    )
    p.add_argument(
        "--check", action="store_true", help="compare with the latest release"
    )
    p.add_argument("--short", action="store_true", help="only the version number")
    p.set_defaults(handler=cmd_version)


def cmd_version(ctx):
    from ..versioninfo import (
        RELEASES_PAGE,
        ReleaseCheckFailed,
        compare,
        latest_release,
        local_version,
    )

    current = local_version() or "unknown"
    info = {
        "version": current,
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
    }
    code = EXIT_OK
    if ctx.args.check:
        try:
            latest = latest_release()
            info["latest"] = latest
            order = compare(current, latest["version"])
            info["outdated"] = order == -1
            code = EXIT_PROBLEM if order == -1 else EXIT_OK
        except ReleaseCheckFailed as exc:
            info["latest"] = None
            info["check_error"] = str(exc)
            code = EXIT_PROBLEM
    out = ctx.out
    if ctx.json:
        out.json(info)
        return code
    if ctx.args.short:
        print(current, file=out.file)
        return code
    out.banner(current, tagline="")
    out.print(
        out.text(
            ("  Python ", "faint"),
            (info["python"], "muted"),
            ("  ·  ", "faint"),
            (info["platform"], "muted"),
        )
    )
    if ctx.args.check:
        if info.get("check_error"):
            out.warn(
                f"Could not check for updates: {info['check_error']}", RELEASES_PAGE
            )
        elif info.get("outdated"):
            out.warn(f"{info['latest']['tag']} is out.", info["latest"]["url"])
        else:
            out.success(f"Up to date (latest release {info['latest']['tag']}).")
    return code
