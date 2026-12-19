"""aniworldplus version"""

from __future__ import annotations

import platform

from . import EXIT_OK


def register(add, common):
    p = add(
        "version",
        "show the version",
        description="Show the version. --check compares it with the latest "
        "release of AniWorld-Downloader Plus on GitHub.\n\n"
        "Exit codes with --check (the same as 'aniworldplus --check-update'):\n"
        "  0  up to date\n  1  an update is available\n  3  the check failed",
    )
    p.add_argument(
        "--check", action="store_true", help="compare with the latest release"
    )
    p.add_argument("--short", action="store_true", help="only the version number")
    p.set_defaults(handler=cmd_version)


def cmd_version(ctx):
    from ...appinfo import check_for_update, update_exit_code
    from ..versioninfo import RELEASES_PAGE, local_version

    current = local_version() or "unknown"
    info = {
        "version": current,
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
    }
    code = EXIT_OK
    if ctx.args.check:
        check = check_for_update(installed=local_version())
        code = update_exit_code(check)
        if check.error or not check.latest:
            info["latest"] = None
            info["check_error"] = check.error or "no release found"
        else:
            info["latest"] = {
                "tag": f"v{check.latest}",
                "version": check.latest,
                "url": check.url,
            }
            info["outdated"] = check.update_available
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
