"""aniworldplus queue: the download queue of the web UI."""

from __future__ import annotations

import argparse
import json
import re
import time
from urllib.parse import urlsplit

from ...constants import (
    ARCHIVE_EPISODE_PATTERN,
    ARCHIVE_PATTERN,
    ARCHIVE_SEASON_PATTERN,
    MEDIATHEK_EPISODE_PATTERN,
    MEDIATHEK_PATTERN,
    MEDIATHEK_SEASON_PATTERN,
    SUPPORTED_PROVIDERS,
)
from . import EXIT_OK, EXIT_PROBLEM, UsageError

# What the web UI's queue groups are called, in order
GROUPS = (
    ("running", "Downloading"),
    ("queued", "Waiting"),
    ("failed", "Needs attention"),
    ("done", "Done"),
)

# --status values: real ones go to the server, groups are filtered here
SERVER_STATUSES = ("queued", "running", "completed", "failed", "cancelled")
STATUS_CHOICES = (
    *SERVER_STATUSES,
    "active",
    "finished",
    "waiting",
    "attention",
    "parked",
    "done",
)

CAUSES = {
    "disk_full": "Disk full",
    "path_missing": "Target folder missing",
    "permission": "No write permission",
    "file_in_use": "File in use",
    "captcha": "Captcha not solved",
    "rate_limited": "Too many requests",
    "blocked": "Blocked by the site",
    "security_blocked": "Blocked by a safety check",
    "hoster_dead": "Hoster has no video",
    "hoster_maintenance": "Hoster in maintenance",
    "not_implemented": "Hoster not supported",
    "episode_missing": "Episode not online",
    "language_missing": "Language not available",
    "provider_layout": "Site changed its layout",
    "dns": "Name lookup failed",
    "tls": "TLS error",
    "timeout": "Timed out",
    "connection": "Connection problem",
    "watchdog_hang": "Download hung",
    "stalled": "Download stalled",
    "cancelled": "Cancelled",
    "ffmpeg_missing": "ffmpeg problem",
    "ffmpeg_failed": "ffmpeg failed",
    "server_error": "Server error at the site",
    "not_found": "Not found",
    "unknown": "Unknown error",
}

LANGUAGES = {
    "german dub": "German Dub",
    "german sub": "German Sub",
    "english dub": "English Dub",
    "english sub": "English Sub",
}
LANGUAGE_ALIASES = {
    "de": "German Dub",
    "ger": "German Dub",
    "ger-dub": "German Dub",
    "gerdub": "German Dub",
    "german": "German Dub",
    "dub": "German Dub",
    "ger-sub": "German Sub",
    "gersub": "German Sub",
    "de-sub": "German Sub",
    "en": "English Sub",
    "eng": "English Sub",
    "eng-sub": "English Sub",
    "en-sub": "English Sub",
    "engsub": "English Sub",
    "eng-dub": "English Dub",
    "en-dub": "English Dub",
    "engdub": "English Dub",
}

# Hosters the web UI can download from, plus the sites with their own player
PROVIDERS = (*SUPPORTED_PROVIDERS, "MangaFire", "HentaiTV", "HentaiHaven")
DEFAULT_LANGUAGE = "German Dub"
DEFAULT_PROVIDER = "VOE"

WINDOW_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------
def _list_options(parser):
    parser.add_argument(
        "--status",
        choices=STATUS_CHOICES,
        metavar="STATUS",
        help="only these rows: running, queued/waiting, attention, parked, failed, "
        "completed/done, cancelled, active, finished",
    )
    parser.add_argument(
        "--watch", action="store_true", help="refresh every few seconds (Ctrl-C ends)"
    )
    parser.add_argument(
        "--interval", type=float, default=2.0, metavar="S", help=argparse.SUPPRESS
    )
    parser.add_argument(
        "--all", action="store_true", help="show every finished row, not the last 8"
    )
    parser.add_argument("--search", metavar="TEXT", help="only titles containing TEXT")


def register(add, common):
    parser = add(
        "queue",
        "show and control the download queue",
        description="Show and control the web UI's download queue.\n\n"
        "Without an action it lists the queue grouped like the web UI.",
    )
    _list_options(parser)
    parser.set_defaults(handler=cmd_list)
    sub = parser.add_subparsers(dest="action", metavar="ACTION")

    def action(name, help_text, handler, **kwargs):
        p = sub.add_parser(
            name,
            help=help_text,
            description=help_text[:1].upper() + help_text[1:],
            parents=[common],
            **kwargs,
        )
        p.set_defaults(handler=handler)
        return p

    p = action("list", "list the queue (the default)", cmd_list)
    _list_options(p)

    p = action("add", "queue series, season or episode URLs", cmd_add)
    p.add_argument("urls", nargs="+", metavar="URL")
    p.add_argument(
        "-l",
        "--language",
        help="German Dub (de), German Sub (ger-sub), English Sub (en), English Dub; "
        "default ANIWORLD_LANGUAGE, else German Dub",
    )
    p.add_argument(
        "-p",
        "--provider",
        help="hoster: "
        + ", ".join(PROVIDERS)
        + "; default ANIWORLD_PROVIDER, else VOE",
    )
    p.add_argument(
        "--path-id", type=int, metavar="N", help="custom download path from the web UI"
    )
    p.add_argument("--title", help="title to show in the queue (only with one series)")
    p.add_argument(
        "--movies", action="store_true", help="with a series URL: include the films"
    )
    p.add_argument(
        "--new-only",
        action="store_true",
        help="skip episodes the web UI already sees on disk",
    )
    p.add_argument(
        "--dry-run", action="store_true", help="list the episodes, queue nothing"
    )

    action("status", "is the queue paused, and the counts", cmd_status)
    action("pause", "hold the queue (the running download is stopped)", cmd_pause)
    action("resume", "lift the pause", cmd_resume)
    action(
        "run-now", "lift every pause for now (button, window, throttle)", cmd_run_now
    )
    p = action(
        "window",
        "set the daily download window, e.g. 01:00-07:00, or 'off'",
        cmd_window,
    )
    p.add_argument("window", metavar="HH:MM-HH:MM|off")

    for name, help_text, handler in (
        ("retry", "queue a failed or cancelled item again", cmd_retry),
        (
            "resume-missing",
            "download only the failed episodes of an item",
            cmd_resume_missing,
        ),
        ("unpark", "run an item that waits for a captcha next", cmd_unpark),
    ):
        p = action(name, help_text, handler)
        p.add_argument("ids", nargs="+", type=int, metavar="ID")

    p = action("cancel", "cancel queued or running items", cmd_cancel)
    p.add_argument("ids", nargs="+", type=int, metavar="ID")
    p.add_argument(
        "--force", action="store_true", help="stop a hanging download right away"
    )
    p = action("rm", "remove items from the queue", cmd_rm)
    p.add_argument("ids", nargs="+", type=int, metavar="ID")
    action("clear-completed", "remove every finished item", cmd_clear_completed)


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------
def error_count(item) -> int:
    try:
        errors = json.loads(item.get("errors") or "[]")
    except (TypeError, ValueError):
        return 0
    return len(errors) if isinstance(errors, list) else 0


def is_parked(item) -> bool:
    return item.get("status") == "queued" and bool(item.get("parked"))


def is_partial(item) -> bool:
    return item.get("status") == "completed" and error_count(item) > 0


def group_of(item) -> str:
    """Same grouping as the web UI's queue page."""
    if is_parked(item):
        return "failed"
    status = item.get("status")
    if status in ("running", "queued", "failed"):
        return status
    return "failed" if is_partial(item) else "done"


# The server filter behind each --status value. "waiting" and "attention"
# match a server filter exactly; "parked" and "done" are narrowed down here,
# so every page of their server filter is read.
SERVER_FILTER = {
    **{status: status for status in (*SERVER_STATUSES, "active", "finished")},
    "waiting": "queued",
    "attention": "failed",
    "parked": "failed",
    "done": "finished",
}
NARROWED_HERE = ("parked", "done")
PAGE_SIZE = 200
MAX_PAGES = 50


def fetch(ctx, status=None, search=None):
    params = {"limit": PAGE_SIZE, "sort": "smart"}
    if SERVER_FILTER.get(status):
        params["status"] = SERVER_FILTER[status]
    if search:
        params["q"] = search
    data = ctx.client.get("queue", **params)
    if status not in NARROWED_HERE:
        return data
    items = list(data.get("items") or [])
    total = data.get("total")
    pages = 1
    while isinstance(total, int) and len(items) < total and pages < MAX_PAGES:
        page = ctx.client.get("queue", **params, offset=len(items))
        rows = page.get("items") or []
        if not rows:
            break
        items.extend(rows)
        pages += 1
    return {**data, "items": items}


def _listing(data, items):
    """The JSON of a listing: the server's total stays, matched counts the rows."""
    return {**data, "items": items, "matched": len(items)}


def filter_items(items, status):
    if status in (None, *SERVER_STATUSES, "active", "finished"):
        return items
    if status == "waiting":
        return [i for i in items if group_of(i) == "queued"]
    if status == "attention":
        return [i for i in items if group_of(i) == "failed"]
    if status == "parked":
        return [i for i in items if is_parked(i)]
    if status == "done":
        return [i for i in items if group_of(i) == "done"]
    return items


def cause_text(item) -> str | None:
    summary = item.get("error_summary") or {}
    causes = summary.get("causes") or []
    if not causes:
        return None
    first = causes[0]
    label = CAUSES.get(first.get("cause"), first.get("cause") or "error")
    count = first.get("count") or 0
    more = len(causes) - 1
    text = label + (f" ({count}×)" if count > 1 else "")
    if more:
        text += f" + {more} more"
    return text


def pause_text(pause) -> tuple[str, str] | None:
    """(chip status, text) for a held queue, None when downloads may run."""
    blocked = (pause or {}).get("blocked")
    if not blocked:
        return None
    from ..ui import ago

    reason = blocked.get("reason")
    until = blocked.get("until")
    if reason == "manual":
        return "paused", "by hand"
    if reason == "window":
        return "paused", f"outside the download window, starts {ago(until)}"
    if reason == "throttle":
        site = blocked.get("site") or "a site"
        return "waiting", f"{site} is throttling, goes on {ago(until)}"
    return "paused", str(reason)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render(out, data, *, show_all=False, status=None):
    """The queue as renderables, grouped like the web UI."""
    from rich.console import Group

    items = filter_items(data.get("items") or [], status)
    ffmpeg = data.get("ffmpeg_progress") or {}
    counts = data.get("counts") or {}
    parts = [_header(out, data.get("pause") or {}, counts)]

    if not items:
        parts.append(
            out.text(
                ("  Nothing here. ", "muted"), out.cmd("aniworldplus queue add URL")
            )
        )
        return Group(*parts)

    grouped = {key: [] for key, _ in GROUPS}
    for item in items:
        grouped[group_of(item)].append(item)

    for key, label in GROUPS:
        rows = grouped[key]
        if not rows:
            continue
        parts.append(out.text(""))
        shown = rows
        hidden = 0
        if key == "done" and not show_all and len(rows) > 8:
            shown, hidden = rows[:8], len(rows) - 8
        parts.append(out.heading(label, len(rows)))
        parts.append(_group_table(out, key, shown, ffmpeg))
        if hidden:
            parts.append(
                out.text(
                    (f"      … {hidden} more, ", "faint"),
                    out.cmd("aniworldplus queue --status done --all"),
                )
            )
    return Group(*parts)


def _header(out, pause, counts):
    sep = out.sep()
    line = out.text(("Queue", "title"))
    held = pause_text(pause)
    line.append(sep[0], style=sep[1])
    if held:
        line.append_text(out.chip(held[0]))
        line.append(" " + held[1], style="warn" if out.color else "")
    else:
        line.append_text(
            out.chip("running" if counts.get("running") else "on", "ready")
        )
    if pause.get("window"):
        line.append(sep[0], style=sep[1])
        line.append(f"window {pause['window']}", style="muted")
    parts = []
    for key, word in (
        ("running", "running"),
        ("queued", "waiting"),
        ("parked", "parked"),
        ("failed", "failed"),
        ("completed", "done"),
    ):
        if counts.get(key):
            parts.append(f"{counts[key]} {word}")
    if parts:
        line.append(sep[0], style=sep[1])
        line.append(", ".join(parts), style="muted")
    return line


def _meta(out, item, *, episodes=True):
    pieces = []
    if item.get("language"):
        pieces.append(item["language"])
    if item.get("provider"):
        pieces.append(item["provider"])
    if episodes:
        n = item.get("total_episodes") or 0
        pieces.append(f"{n} episode" + ("" if n == 1 else "s"))
    return (" · " if out.unicode else " - ").join(pieces)


def _row(out, ident, title, meta, when):
    """One line of a queue row: id, title, then meta and time on the right.

    On a narrow terminal the meta (language, hoster, episodes) is cut first,
    then left out; the id and at least a part of the title always stay.
    """
    width = out.console.width
    when_width = len(str(when))
    title_min = 16 if width >= 60 else 10
    # id column (at least 4) and the three gaps between the four columns
    free = width - max(4, len(ident)) - when_width - 3
    # The title keeps two thirds of the free room on narrow terminals
    budget = free if width >= 100 else free - max(title_min, free * 2 // 3)
    meta = str(meta or "")
    if budget < 8:
        meta = ""
    elif len(meta) > budget:
        meta = meta[: budget - 1].rstrip() + ("…" if out.unicode else ".")
    grid = out.grid(
        {"justify": "right", "style": "faint", "no_wrap": True, "min_width": 4},
        {
            "ratio": 1,
            "no_wrap": True,
            "overflow": "ellipsis",
            "min_width": title_min,
        },
        {"style": "muted", "no_wrap": True, "justify": "right"},
        {
            "justify": "right",
            "style": "faint",
            "no_wrap": True,
            "min_width": 18 if width >= 100 else 0,
        },
        expand=True,
    )
    grid.add_row(ident, title, meta, when)
    return grid


def _detail(out, *parts):
    """A second line under a row, indented past the id column."""
    line = out.text("     ", *parts)
    line.no_wrap = True
    line.overflow = "ellipsis"
    return line


def _group_table(out, key, items, ffmpeg):
    from rich.console import Group

    from ..ui import ago, duration, size

    dot = " · " if out.unicode else " - "
    lines = []
    for item in items:
        ident = f"#{item.get('id')}"
        title = out.text((item.get("title") or "?", "title"))
        if key == "running":
            total = item.get("total_episodes") or 0
            current = min((item.get("current_episode") or 0) + 1, total or 1)
            lines.append(
                _row(
                    out,
                    ident,
                    title,
                    _meta(out, item, episodes=False),
                    f"started {ago(item.get('started_at'))}",
                )
            )
            fraction = None
            if ffmpeg.get("active"):
                fraction = (ffmpeg.get("percent") or 0) / 100
            bar = out.bar(fraction if fraction is not None else 0, 24)
            bar.append(
                f" {fraction * 100:3.0f}%  " if fraction is not None else "  ",
                style="brand" if out.color else "",
            )
            stats = [f"episode {current} of {total}"]
            if ffmpeg.get("active"):
                done, whole = ffmpeg.get("bytes_done"), ffmpeg.get("bytes_total")
                if done is not None:
                    approx = "" if ffmpeg.get("bytes_total_exact") else "~"
                    stats.append(
                        f"{size(done)} / {approx}{size(whole)}" if whole else size(done)
                    )
                if ffmpeg.get("eta_seconds") is not None:
                    stats.append(f"~{duration(ffmpeg['eta_seconds'])} left")
                speed = ffmpeg.get("bandwidth") or ffmpeg.get("speed")
                if speed:
                    stats.append(str(speed))
            lines.append(_detail(out, bar, (dot.join(stats), "muted")))
            if item.get("captcha_url"):
                lines.append(
                    _detail(
                        out,
                        out.chip("parked", "captcha"),
                        ("  solve it in the browser: ", "warn"),
                        item["captcha_url"],
                    )
                )
        elif key == "queued":
            lines.append(
                _row(
                    out,
                    ident,
                    title,
                    _meta(out, item),
                    f"added {ago(item.get('created_at'))}",
                )
            )
        elif key == "failed":
            lines.append(
                _row(
                    out,
                    ident,
                    title,
                    _meta(out, item),
                    ago(item.get("completed_at") or item.get("created_at")),
                )
            )
            lines.append(_attention_line(out, item))
        else:
            took = item.get("duration_seconds")
            meta = _meta(out, item)
            if took:
                meta += dot + f"took {duration(took)}"
            status = "cancelled" if item.get("status") == "cancelled" else "complete"
            when = out.text(out.dot(status), " ", ago(item.get("completed_at")))
            lines.append(_row(out, ident, title, meta, when))
    return Group(*lines)


def _attention_line(out, item):
    ident = item.get("id")
    cause = cause_text(item)
    arrow = "  → " if out.unicode else "  -> "
    if is_parked(item):
        return _detail(
            out,
            out.chip("parked"),
            ("  waiting for a captcha", "warn"),
            (arrow, "faint"),
            out.cmd(f"aniworldplus queue unpark {ident}"),
        )
    if is_partial(item):
        failed = error_count(item)
        total = item.get("total_episodes") or 0
        return _detail(
            out,
            out.chip("partial"),
            (f"  {failed} of {total} failed", "warn"),
            (f": {cause}" if cause else "", "muted"),
            (arrow, "faint"),
            out.cmd(f"aniworldplus queue resume-missing {ident}"),
        )
    return _detail(
        out,
        out.chip("failed"),
        (f"  {cause or 'failed'}", "error"),
        (arrow, "faint"),
        out.cmd(f"aniworldplus queue retry {ident}"),
    )


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_list(ctx):
    args = ctx.args
    status = getattr(args, "status", None)
    search = getattr(args, "search", None)
    if getattr(args, "watch", False):
        return _watch(ctx, status, search)
    data = fetch(ctx, status, search)
    if ctx.json:
        items = filter_items(data.get("items") or [], status)
        ctx.out.json(_listing(data, items))
        return EXIT_OK
    ctx.out.print(render(ctx.out, data, show_all=args.all, status=status))
    return EXIT_OK


def _watch(ctx, status, search):
    from . import Poller

    interval = max(0.5, float(getattr(ctx.args, "interval", 2.0) or 2.0))
    out = ctx.out
    poller = Poller(out)

    def load():
        return poller.call(lambda: fetch(ctx, status, search))

    if ctx.json:
        while True:
            data = load()
            items = filter_items(data.get("items") or [], status)
            print(
                json.dumps(_listing(data, items), ensure_ascii=False),
                file=out.file,
                flush=True,
            )
            time.sleep(interval)
    if not out.animate:
        while True:
            out.print(
                render(
                    out,
                    load(),
                    show_all=ctx.args.all,
                    status=status,
                )
            )
            out.print("")
            time.sleep(interval)
    from rich.live import Live

    def frame():
        from rich.console import Group

        body = render(out, load(), show_all=ctx.args.all, status=status)
        foot = out.text(
            ("\n  refreshing every ", "faint"),
            (f"{interval:g} s", "faint"),
            (" · Ctrl-C ends", "faint"),
        )
        return Group(body, foot)

    with Live(frame(), console=out.console, auto_refresh=False, screen=False) as live:
        while True:
            time.sleep(interval)
            live.update(frame(), refresh=True)


def cmd_status(ctx):
    pause = ctx.client.get("queue/pause")
    counts = ctx.client.get("queue/counts").get("counts") or {}
    if ctx.json:
        ctx.out.json({"pause": pause, "counts": counts})
        return EXIT_OK
    out = ctx.out
    held = pause_text(pause)
    rows = [
        (
            "state",
            out.text(out.chip(held[0]), "  " + held[1])
            if held
            else out.chip("on", "downloads run"),
        ),
        ("window", pause.get("window") or "none (always)"),
    ]
    for key, label in (
        ("running", "running"),
        ("queued", "waiting"),
        ("parked", "parked"),
        ("failed", "failed"),
        ("completed", "done"),
        ("cancelled", "cancelled"),
    ):
        rows.append((label, str(counts.get(key, 0))))
    out.print(out.panel(out.kv(rows), "Queue"))
    return EXIT_OK


def _pause_post(ctx, body, message):
    state = ctx.client.post("queue/pause", body)
    if ctx.json:
        ctx.out.json(state)
        return EXIT_OK
    ctx.out.success(message)
    held = pause_text(state)
    if held:
        ctx.out.hint(f"  queue: {held[1]}")
    return EXIT_OK


def cmd_pause(ctx):
    return _pause_post(ctx, {"paused": True}, "Queue paused.")


def cmd_resume(ctx):
    return _pause_post(ctx, {"paused": False}, "Queue resumed.")


def cmd_run_now(ctx):
    return _pause_post(ctx, {"run_now": True}, "Every pause lifted for now.")


def cmd_window(ctx):
    value = ctx.args.window.strip()
    if value.lower() in ("off", "none", "-", ""):
        return _pause_post(ctx, {"window": ""}, "Download window removed.")
    if not WINDOW_RE.match(value) or value[:5] == value[6:]:
        raise UsageError("window must look like 01:00-07:00 (or 'off')")
    return _pause_post(ctx, {"window": value}, f"Downloads only run {value}.")


def _each(ctx, ids, path_for, message, *, method="post"):
    results = []
    failed = 0
    for ident in ids:
        try:
            call = getattr(ctx.client, method)
            data = call(path_for(ident))
            results.append({"id": ident, "ok": True, **(data or {})})
            if not ctx.json:
                ctx.out.success(message(ident, data or {}))
        except Exception as exc:
            from ..client import ApiError

            if not isinstance(exc, ApiError):
                raise
            failed += 1
            results.append({"id": ident, "ok": False, "error": exc.message})
            if not ctx.json:
                ctx.out.error(f"#{ident}: {exc.message}")
    if ctx.json:
        ctx.out.json({"ok": not failed, "results": results})
    return EXIT_PROBLEM if failed else EXIT_OK


def cmd_retry(ctx):
    return _each(
        ctx,
        ctx.args.ids,
        lambda i: f"queue/{i}/retry",
        lambda i, d: f"#{i} queued again.",
    )


def cmd_resume_missing(ctx):
    return _each(
        ctx,
        ctx.args.ids,
        lambda i: f"queue/{i}/resume",
        lambda i, d: f"#{i}: {d.get('queued', '?')} failed episode(s) queued again.",
    )


def cmd_unpark(ctx):
    return _each(
        ctx,
        ctx.args.ids,
        lambda i: f"queue/{i}/unpark",
        lambda i, d: f"#{i} runs next, solve the captcha in the web UI.",
    )


def cmd_cancel(ctx):
    ids = ctx.args.ids
    what = ", ".join(f"#{i}" for i in ids)
    word = "Force-cancel" if ctx.args.force else "Cancel"
    if not ctx.confirm(f"{word} {what}?"):
        return ctx.declined("Nothing cancelled.")
    path = "force-cancel" if ctx.args.force else "cancel"
    return _each(
        ctx, ids, lambda i: f"queue/{i}/{path}", lambda i, d: f"#{i} cancelled."
    )


def cmd_rm(ctx):
    ids = ctx.args.ids
    what = ", ".join(f"#{i}" for i in ids)
    if not ctx.confirm(f"Remove {what} from the queue?"):
        return ctx.declined("Nothing removed.")
    return _each(
        ctx, ids, lambda i: f"queue/{i}", lambda i, d: f"#{i} removed.", method="delete"
    )


def cmd_clear_completed(ctx):
    if not ctx.confirm("Remove every finished item from the queue?"):
        return ctx.declined("Nothing removed.")
    data = ctx.client.delete("queue/completed")
    if ctx.json:
        ctx.out.json(data)
    else:
        ctx.out.success("Finished items removed.")
    return EXIT_OK


# ---------------------------------------------------------------------------
# queue add
# ---------------------------------------------------------------------------
_EPISODE_RE = re.compile(r"/(staffel-\d+|filme)/(episode|film)-\d+/?$", re.IGNORECASE)
_SEASON_RE = re.compile(r"/(staffel-\d+|filme)/?$", re.IGNORECASE)


def provider_from(value, default=DEFAULT_PROVIDER):
    """The provider's canonical name; UsageError for one the web UI lacks."""
    raw = (value or default or "").strip()
    for name in PROVIDERS:
        if name.lower() == raw.lower():
            return name
    raise UsageError(f"unknown provider '{raw}': use one of {', '.join(PROVIDERS)}")


def _setting(name, fallback):
    """A default from the environment or the .env, else the fallback."""
    from ..client import resolve_setting

    return resolve_setting(None, name, fallback)[0]


def language_from(value, default=DEFAULT_LANGUAGE):
    if not value:
        return default
    key = value.strip().lower().replace("_", " ")
    if key in LANGUAGES:
        return LANGUAGES[key]
    alias = LANGUAGE_ALIASES.get(key.replace(" ", "-"))
    if alias:
        return alias
    raise UsageError(
        f"unknown language '{value}': use German Dub (de), German Sub (ger-sub), "
        "English Sub (en) or English Dub (en-dub)"
    )


def _series_of(url: str) -> str:
    """The series page of a season or episode URL."""
    if MEDIATHEK_PATTERN.fullmatch(url):
        return re.sub(r"&staffel=\d+(?:&folge=\d+)?$", "", url)
    upload = ARCHIVE_PATTERN.fullmatch(url)
    if upload:
        return url[: upload.end("id")]
    path = urlsplit(url).path
    match = re.search(r"/(staffel-\d+|filme)(/|$)", path, re.IGNORECASE)
    if not match:
        return url.rstrip("/")
    return url[: url.index(path) + match.start()].rstrip("/") if path else url


def _is_episode(url):
    return bool(
        MEDIATHEK_EPISODE_PATTERN.fullmatch(url)
        or ARCHIVE_EPISODE_PATTERN.fullmatch(url)
        or _EPISODE_RE.search(urlsplit(url).path)
    )


def _is_season(url):
    return bool(
        MEDIATHEK_SEASON_PATTERN.fullmatch(url)
        or ARCHIVE_SEASON_PATTERN.fullmatch(url)
        or _SEASON_RE.search(urlsplit(url).path)
    )


def _slug_title(url):
    slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    return slug.replace("-", " ").title() or url


def expand(ctx, url, *, movies=False, language=None, new_only=False):
    """(series_url, [episode urls], skipped) for one URL, using the web UI."""
    client = ctx.client
    url = url.strip()
    if _is_episode(url):
        return _series_of(url), [url], 0
    if _is_season(url):
        series_url = _series_of(url)
        seasons = [{"url": url}]
    else:
        series_url = url.rstrip("/")
        seasons = (
            client.get("seasons", url=series_url, _timeout=60).get("seasons") or []
        )
        if not movies:
            seasons = [s for s in seasons if not s.get("are_movies")] or seasons
    episodes = []
    skipped = 0
    for season in seasons:
        rows = (
            client.get(
                "episodes", url=season.get("url"), series_url=series_url, _timeout=90
            ).get("episodes")
            or []
        )
        for row in rows:
            link = row.get("url") if isinstance(row, dict) else row
            if not link:
                continue
            languages = (
                row.get("available_languages") if isinstance(row, dict) else None
            )
            if languages and language and language not in languages:
                skipped += 1
                continue
            if new_only and isinstance(row, dict) and row.get("downloaded"):
                skipped += 1
                continue
            episodes.append(link)
    return series_url, episodes, skipped


def cmd_add(ctx):
    args = ctx.args
    language = language_from(
        args.language or _setting("ANIWORLD_LANGUAGE", DEFAULT_LANGUAGE)
    )
    provider = provider_from(
        args.provider or _setting("ANIWORLD_PROVIDER", DEFAULT_PROVIDER)
    )
    for url in args.urls:
        if not re.match(r"^https?://", url.strip(), re.IGNORECASE):
            raise UsageError(f"not a URL: {url}")
    if args.title:
        series = {
            _series_of(u.strip())
            if _is_episode(u.strip()) or _is_season(u.strip())
            else u.strip().rstrip("/")
            for u in args.urls
        }
        if len(series) > 1:
            raise UsageError("--title needs URLs of one series, not several")
    plan = {}
    order = []
    total_skipped = 0
    for url in args.urls:
        if ctx.out.animate:
            with ctx.out.console.status(f"Reading {url} …", spinner="dots"):
                series_url, episodes, skipped = expand(
                    ctx,
                    url,
                    movies=args.movies,
                    language=language,
                    new_only=args.new_only,
                )
        else:
            series_url, episodes, skipped = expand(
                ctx, url, movies=args.movies, language=language, new_only=args.new_only
            )
        total_skipped += skipped
        if series_url not in plan:
            plan[series_url] = []
            order.append(series_url)
        for episode in episodes:
            if episode not in plan[series_url]:
                plan[series_url].append(episode)

    results = []
    problems = 0
    for series_url in order:
        episodes = plan[series_url]
        title = args.title
        if not title:
            try:
                title = ctx.client.get("series", url=series_url, _timeout=60).get(
                    "title"
                )
            except Exception:
                title = None
            title = title or _slug_title(series_url)
        entry = {
            "title": title,
            "series_url": series_url,
            "episodes": len(episodes),
            "language": language,
            "provider": provider,
        }
        if not episodes:
            problems += 1
            results.append(
                {**entry, "ok": False, "error": f"no episodes in {language}"}
            )
            if not ctx.json:
                ctx.out.error(f"{title}: no episodes found in {language}.")
            continue
        if args.dry_run:
            results.append({**entry, "ok": True, "dry_run": True, "urls": episodes})
            if not ctx.json:
                ctx.out.info(
                    f"{title}: would queue {len(episodes)} episode(s), {language} · {provider}"
                )
                for episode in episodes[:50]:
                    ctx.out.print(ctx.out.text(("    " + episode, "faint")))
                if len(episodes) > 50:
                    ctx.out.print(
                        ctx.out.text((f"    … {len(episodes) - 50} more", "faint"))
                    )
            continue
        body = {
            "title": title,
            "series_url": series_url,
            "episodes": episodes,
            "language": language,
            "provider": provider,
        }
        if args.path_id is not None:
            body["custom_path_id"] = args.path_id
        from ..client import ApiError

        try:
            data = ctx.client.post("download", body)
        except ApiError as exc:
            if exc.status == 409 and exc.payload.get("error") == "already_queued":
                results.append(
                    {
                        **entry,
                        "ok": True,
                        "queued": 0,
                        "skipped": exc.payload.get("skipped"),
                    }
                )
                if not ctx.json:
                    ctx.out.warn(f"{title}: these episodes are already in the queue.")
                continue
            problems += 1
            results.append({**entry, "ok": False, "error": exc.message})
            if not ctx.json:
                ctx.out.error(f"{title}: {exc.message}")
            continue
        results.append({**entry, "ok": True, **data})
        if not ctx.json:
            skipped = data.get("skipped") or 0
            note = f", {skipped} already queued" if skipped else ""
            ctx.out.success(
                f"{title}: {data.get('queued', len(episodes))} episode(s) queued as "
                f"#{data.get('queue_id')} ({language} · {provider}{note})."
            )
    if total_skipped and not ctx.json:
        ctx.out.hint(
            f"  {total_skipped} episode(s) left out (not in {language} or already on disk)"
        )
    if ctx.json:
        ctx.out.json({"ok": not problems, "results": results})
    elif not args.dry_run and not problems:
        ctx.out.hint("  follow it with: aniworldplus queue --watch")
    return EXIT_PROBLEM if problems else EXIT_OK
