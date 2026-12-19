"""aniworldplus doctor: is everything in place to download?

Read-only: it never installs anything, it only looks.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

from . import EXIT_OK, EXIT_PROBLEM

PASS, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"


def register(add, common):
    p = add(
        "doctor",
        "check ffmpeg, Chromium, disks, config and the web UI",
        description="Check ffmpeg, ffprobe, Chromium, Xvfb, free disk space, the "
        "config folder,\nthe web UI and its queue worker, and whether a newer "
        "release is out.\nExit 1 when a check fails (warnings do not count).",
    )
    p.add_argument(
        "--offline", action="store_true", help="skip the GitHub release check"
    )
    p.set_defaults(handler=cmd_doctor)


class Check:
    def __init__(self, area, name, status, detail="", hint=None):
        self.area, self.name, self.status, self.detail, self.hint = (
            area,
            name,
            status,
            detail,
            hint,
        )

    def as_dict(self):
        return {
            "area": self.area,
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "hint": self.hint,
        }


def _first_line(cmd):
    try:
        done = subprocess.run(
            cmd, capture_output=True, text=True, timeout=8, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = (done.stdout or done.stderr or "").strip().splitlines()
    return text[0] if text else ""


def _find_binary(name, config_dir):
    found = shutil.which(name)
    if found:
        return found
    if config_dir:
        # where the dependency manager unpacks portable builds, a few levels deep
        binary = name + (".exe" if os.name == "nt" else "")
        for pattern in (binary, f"*/{binary}", f"*/*/{binary}", f"*/*/*/{binary}"):
            for candidate in sorted(Path(config_dir).glob(pattern)):
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
    return None


def check_binary(name, config_dir, *, required=True):
    path = _find_binary(name, config_dir)
    if not path:
        return Check(
            "tools",
            name,
            FAIL if required else WARN,
            "not found",
            f"Install {name} (e.g. 'sudo apt install ffmpeg') or let aniworld fetch it.",
        )
    line = _first_line([path, "-version"]) or ""
    version = line.split(" version ")[1].split()[0] if " version " in line else ""
    return Check("tools", name, PASS, f"{version}  {path}".strip())


def _browsers_path():
    value = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if value and value != "0":
        return Path(value).expanduser()
    system = platform.system()
    if system == "Windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ms-playwright"
    if system == "Darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(cache) / "ms-playwright"


def check_chromium():
    try:
        import importlib.util

        if importlib.util.find_spec("patchright") is None:
            return Check(
                "tools",
                "Chromium",
                WARN,
                "patchright not installed",
                "pip install patchright",
            )
    except (ImportError, ValueError):
        return Check("tools", "Chromium", WARN, "patchright not installed")
    root = _browsers_path()
    found = sorted(root.glob("chromium-*")) if root.is_dir() else []
    found = [p for p in found if "headless" not in p.name]
    if found:
        return Check("tools", "Chromium", PASS, f"{found[-1].name}  {root}")
    no_auto = os.environ.get("ANIWORLD_NO_AUTO_INSTALL", "0").strip() == "1"
    return Check(
        "tools",
        "Chromium",
        WARN,
        f"not installed in {root}",
        "Captcha sites need it. "
        + (
            "Install it with 'patchright install chromium'."
            if no_auto
            else "aniworld installs it on first use."
        ),
    )


def check_xvfb():
    if platform.system() != "Linux":
        return None
    if os.environ.get("DISPLAY"):
        return Check(
            "tools", "Xvfb", SKIP, f"not needed, DISPLAY={os.environ['DISPLAY']}"
        )
    path = shutil.which("Xvfb")
    if path:
        return Check("tools", "Xvfb", PASS, path)
    return Check(
        "tools",
        "Xvfb",
        WARN,
        "not found and no DISPLAY",
        "Headless captcha solving needs it: sudo apt install xvfb",
    )


def check_config_dir(config_dir):
    path = Path(config_dir)
    if not path.is_dir():
        return Check("config", "config folder", FAIL, f"{path} does not exist")
    if not os.access(path, os.W_OK):
        return Check("config", "config folder", FAIL, f"{path} is not writable")
    env = path / ".env"
    detail = str(path) + ("" if env.exists() else "  (no .env yet)")
    return Check("config", "config folder", PASS, detail)


def _min_free():
    try:
        return max(0.0, float(os.environ.get("ANIWORLD_MIN_FREE_GB", "5")))
    except ValueError:
        return 5.0


def check_disk(label, path, needed_gb):
    from ..ui import size

    target = Path(path)
    probe = target
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError as exc:
        return Check(
            "disk",
            label,
            FAIL,
            f"{target}: cannot read free space ({exc.strerror or exc})",
        )
    free_gb = usage.free / 1024**3
    detail = f"{size(usage.free)} free of {size(usage.total)}  {target}"
    if not target.exists():
        detail += "  (created on first download)"
    if needed_gb and free_gb < needed_gb:
        return Check(
            "disk",
            label,
            FAIL,
            detail,
            f"Below ANIWORLD_MIN_FREE_GB={needed_gb:g}, downloads are refused.",
        )
    if free_gb < max(needed_gb * 2, 10):
        return Check("disk", label, WARN, detail)
    return Check("disk", label, PASS, detail)


def _source(source, flag, name):
    """Where a setting came from, in words."""
    return {
        "flag": flag,
        "environment": f"{name} in the environment",
        ".env": f"{name} in the .env",
        "default": "default",
    }.get(source, source)


def check_server(ctx):
    from ..client import ApiError, ServerUnreachable

    client = ctx.client
    connection = ctx.connection
    checks = [
        Check(
            "web UI",
            "address",
            PASS,
            f"{client.server}  (from "
            + _source(connection["server_source"], "--server", "ANIWORLD_SERVER")
            + ")",
        ),
        Check(
            "web UI",
            "API key",
            PASS if client.api_key else SKIP,
            "set (from "
            + _source(connection["api_key_source"], "--api-key", "ANIWORLD_API_KEY")
            + ")"
            if client.api_key
            else "not set",
        ),
    ]
    try:
        ping = client.get("ping", _timeout=5)
    except ServerUnreachable as exc:
        checks.append(
            Check(
                "web UI",
                "reachable",
                FAIL,
                f"{client.server}: {exc.reason or 'no answer'}",
                "Start it with 'aniworldplus -w' or set --server / ANIWORLD_SERVER.",
            )
        )
        return checks, None
    except ApiError as exc:
        checks.append(
            Check("web UI", "reachable", FAIL, f"{client.server}: {exc.message}")
        )
        return checks, None
    who = ping.get("method")
    scope = ping.get("scope")
    detail = f"{client.server}  v{ping.get('version')}"
    if who == "none" and ping.get("auth_enabled"):
        checks.append(
            Check(
                "web UI",
                "reachable",
                WARN,
                detail + "  (not logged in)",
                "Pass --api-key for queue and library commands.",
            )
        )
    else:
        checks.append(Check("web UI", "reachable", PASS, f"{detail}  ({scope} access)"))
    try:
        health = client.get("health", _timeout=10)
    except ApiError as exc:
        health = exc.payload if exc.status == 503 else None
        if health is None:
            checks.append(Check("web UI", "health", WARN, exc.message))
            return checks, ping
    except ServerUnreachable:
        return checks, ping
    alive = health.get("worker_alive")
    checks.append(
        Check(
            "web UI",
            "queue worker",
            PASS if alive else FAIL,
            "running" if alive else "not running",
            None if alive else "Restart the web UI.",
        )
    )
    for problem in health.get("problems") or []:
        if "queue worker" in problem:
            continue
        checks.append(Check("web UI", "health", WARN, problem))
    for disk in health.get("disks") or []:
        free = disk.get("free_gb")
        status = FAIL if disk.get("low") or free is None else PASS
        detail = "unavailable" if free is None else f"{free:.1f} GB free"
        checks.append(Check("disk", f"server: {disk.get('label')}", status, detail))
    return checks, ping


def check_release(current, offline):
    from ..versioninfo import RELEASES_PAGE, ReleaseCheckFailed, compare, latest_release

    if offline:
        return Check("version", "latest release", SKIP, "skipped (--offline)")
    try:
        latest = latest_release(timeout=5)
    except ReleaseCheckFailed as exc:
        return Check(
            "version", "latest release", SKIP, f"could not check: {exc}", RELEASES_PAGE
        )
    order = compare(current, latest["version"])
    if order == -1:
        return Check(
            "version",
            "latest release",
            WARN,
            f"{latest['tag']} is out, you run {current}",
            latest["url"],
        )
    if order is None:
        return Check(
            "version",
            "latest release",
            SKIP,
            f"latest is {latest['tag']}, you run {current}",
        )
    return Check("version", "latest release", PASS, f"up to date ({latest['tag']})")


def gather(ctx):
    from ...config import ANIWORLD_CONFIG_DIR
    from ..versioninfo import local_version

    current = local_version()
    checks = [
        Check(
            "version",
            "aniworld",
            PASS,
            f"{current or 'unknown'}  Python {platform.python_version()}  {platform.system()} {platform.machine()}",
        )
    ]
    checks.append(check_binary("ffmpeg", ANIWORLD_CONFIG_DIR))
    checks.append(check_binary("ffprobe", ANIWORLD_CONFIG_DIR, required=False))
    checks.append(check_chromium())
    xvfb = check_xvfb()
    if xvfb:
        checks.append(xvfb)
    checks.append(check_config_dir(ANIWORLD_CONFIG_DIR))
    raw = os.environ.get("ANIWORLD_DOWNLOAD_PATH", "").strip()
    download = Path(raw).expanduser() if raw else Path.home() / "Downloads"
    if not download.is_absolute():
        download = Path.home() / download
    checks.append(check_disk("download path", download, _min_free()))
    server_checks, _ = check_server(ctx)
    checks.extend(server_checks)
    checks.append(check_release(current, ctx.args.offline))
    return checks


def cmd_doctor(ctx):
    out = ctx.out
    if out.animate:
        with out.console.status("Checking …", spinner="dots"):
            checks = gather(ctx)
    else:
        checks = gather(ctx)
    failed = [c for c in checks if c.status == FAIL]
    warned = [c for c in checks if c.status == WARN]
    if ctx.json:
        out.json({"ok": not failed, "checks": [c.as_dict() for c in checks]})
        return EXIT_PROBLEM if failed else EXIT_OK

    chip_for = {
        PASS: ("ok", "ok"),
        WARN: ("warn", "warn"),
        FAIL: ("fail", "fail"),
        SKIP: ("skipped", "skip"),
    }
    table = out.table(
        ("", {"no_wrap": True}),
        ("Area", {"style": "faint", "no_wrap": True}),
        ("Check", {"style": "title", "no_wrap": True}),
        ("Result", {"ratio": 1, "overflow": "fold"}),
        expand=True,
        show_header=False,
    )
    for check in checks:
        status, label = chip_for[check.status]
        detail = out.text(
            (check.detail, "muted" if check.status in (PASS, SKIP) else "")
        )
        if check.hint and check.status in (WARN, FAIL):
            detail.append(
                "\n" + ("→ " if out.unicode else "-> ") + check.hint, style="faint"
            )
        table.add_row(out.chip(status, label), check.area, check.name, detail)
    out.print(
        out.text(("Doctor", "title"), out.sep(), (f"{len(checks)} checks", "muted"))
    )
    out.line()
    out.print(table)
    out.line()
    if failed:
        out.error(
            f"{len(failed)} check(s) failed"
            + (f", {len(warned)} warning(s)." if warned else ".")
        )
        return EXIT_PROBLEM
    if warned:
        out.warn(f"All essential checks passed, {len(warned)} warning(s).")
    else:
        out.success("Everything looks good.")
    return EXIT_OK
