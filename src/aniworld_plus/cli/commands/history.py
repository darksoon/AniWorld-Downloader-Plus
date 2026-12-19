"""aniworldplus history: finished downloads and the statistics page."""

from __future__ import annotations

from datetime import date

from . import EXIT_OK

STATUSES = ("ok", "present", "retry", "failed")
STATUS_ALIASES = {
    "done": "ok",
    "complete": "ok",
    "error": "failed",
    "skipped": "present",
}
RANGES = ("week", "month", "30d", "all")
CHIP_FOR = {
    "ok": "complete",
    "present": "present",
    "retry": "retry",
    "failed": "failed",
}
LABEL_FOR = {"ok": "done", "present": "skipped", "retry": "retry", "failed": "failed"}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def register(add, common):
    parser = add(
        "history",
        "finished downloads, and statistics with a chart per day",
        description="Download history of the web UI.\n\n"
        "statuses: ok (done), present (file was already there), retry, failed",
    )
    _list_options(parser)
    parser.set_defaults(handler=cmd_list)
    sub = parser.add_subparsers(dest="action", metavar="ACTION")
    p = sub.add_parser("list", help="recent downloads (the default)", parents=[common])
    _list_options(p)
    p.set_defaults(handler=cmd_list)
    p = sub.add_parser(
        "stats",
        help="totals, a bar chart per day and hoster reliability",
        description="Totals, a bar chart per day and hoster reliability.",
        parents=[common],
    )
    p.add_argument(
        "--range",
        choices=RANGES,
        default="week",
        help="week (this week), month, 30d or all (per week)",
    )
    p.set_defaults(handler=cmd_stats)


def _list_options(parser):
    parser.add_argument(
        "--limit", type=int, default=20, metavar="N", help="rows (default 20)"
    )
    parser.add_argument(
        "--status", metavar="STATUS", help="ok, present, retry or failed"
    )
    parser.add_argument("--search", metavar="TEXT", help="title contains TEXT")


def _status(value):
    if not value:
        return ""
    value = value.strip().lower()
    value = STATUS_ALIASES.get(value, value)
    if value not in STATUSES:
        from . import UsageError

        raise UsageError(f"unknown status '{value}': use ok, present, retry or failed")
    return value


def cmd_list(ctx):
    from ..ui import ago, duration, size

    args = ctx.args
    limit = max(1, min(int(args.limit or 20), 500))
    data = ctx.client.get(
        "history",
        limit=limit,
        status=_status(args.status),
        search=(args.search or "").strip(),
    )
    items = data.get("items") or []
    if ctx.json:
        ctx.out.json(data)
        return EXIT_OK
    out = ctx.out
    if not items:
        out.info(
            "No downloads in the history"
            + (" match." if args.search or args.status else " yet.")
        )
        return EXIT_OK
    # Narrow terminals lose Took, Size and Hoster before the title shrinks
    width = out.console.width
    columns = [
        (
            "When",
            {"style": "faint", "no_wrap": True},
            lambda r, t: ago(r.get("finished_at")),
        ),
        (
            "Title",
            {"ratio": 1, "no_wrap": True, "overflow": "ellipsis", "min_width": 16},
            lambda r, t: t,
        ),
        (
            "Episode",
            {"no_wrap": True, "style": "key"},
            lambda r, t: r.get("label") or "",
        ),
        (
            "Status",
            {"no_wrap": True},
            lambda r, t: out.chip(
                CHIP_FOR.get(r.get("status") or "", r.get("status") or ""),
                LABEL_FOR.get(r.get("status") or "", r.get("status") or ""),
            ),
        ),
    ]
    if width >= 72:
        columns.append(
            (
                "Hoster",
                {
                    "no_wrap": True,
                    "style": "muted",
                    "overflow": "ellipsis",
                    "max_width": 12,
                },
                lambda r, t: r.get("hoster") or "–",
            )
        )
    if width >= 86:
        columns.append(
            (
                "Size",
                {"justify": "right", "no_wrap": True},
                lambda r, t: size(r.get("size")) if r.get("size") else "–",
            )
        )
    if width >= 100:
        columns.append(
            (
                "Took",
                {"justify": "right", "no_wrap": True, "style": "muted"},
                lambda r, t: duration(r.get("seconds")) if r.get("seconds") else "–",
            )
        )
    table = out.table(*((name, options) for name, options, _ in columns), expand=True)
    for row in items:
        status = row.get("status") or ""
        title = row.get("title") or "?"
        if status == "failed" and row.get("error"):
            title = out.text((title, ""), ("  " + str(row["error"])[:80], "error"))
        table.add_row(*(cell(row, title) for _, _, cell in columns))
    out.print(table)
    total = data.get("total")
    if total and total > len(items):
        out.hint(f"  {len(items)} of {total}, more with --limit")
    return EXIT_OK


def _bucket_label(bucket, unit):
    try:
        day = date.fromisoformat(str(bucket.get("date"))[:10])
    except ValueError:
        return str(bucket.get("date") or bucket.get("week") or "?")
    if unit == "week":
        return f"wk {day.isocalendar()[1]:02d} {day:%d.%m}"
    return f"{WEEKDAYS[day.weekday()]} {day:%d.%m}"


def chart(out, data):
    """One bar per day (or week) of the range."""
    buckets = data.get("buckets") or []
    unit = data.get("unit") or "day"
    today = data.get("today")
    peak = max((b.get("episodes") or 0) for b in buckets) if buckets else 0
    grid = out.grid(
        {"no_wrap": True, "style": "muted"},
        {"no_wrap": True},
        {"no_wrap": True, "justify": "right"},
        {"no_wrap": True, "style": "faint", "justify": "right"},
    )
    width = 34 if (out.width or 100) >= 80 else 20
    for bucket in buckets:
        episodes = bucket.get("episodes") or 0
        label = _bucket_label(bucket, unit)
        is_today = unit == "day" and str(bucket.get("date")) == str(today)
        if bucket.get("future"):
            bar = out.text(("·" if out.unicode else ".", "faint"))
            grid.add_row(out.text((label, "faint")), bar, "", "")
            continue
        color = "#c4b5fd" if is_today else None
        bar = out.block_bar(episodes / peak if peak else 0, width, color=color)
        if not episodes:
            bar = out.text(("│" if out.unicode else "|", "faint"))
        from ..ui import size

        grid.add_row(
            out.text((label, "title" if is_today else "muted")),
            bar,
            out.text((str(episodes), "title" if episodes else "faint")),
            size(bucket.get("bytes")) if bucket.get("bytes") else "",
        )
    return grid


def hosters_table(out, hosters):
    from ..ui import rate

    table = out.table(
        ("Hoster", {"no_wrap": True}),
        ("Done", {"justify": "right"}),
        ("Failed", {"justify": "right"}),
        ("Success", {"no_wrap": True}),
        ("Speed", {"justify": "right", "style": "muted", "no_wrap": True}),
    )
    for hoster in hosters:
        success = hoster.get("rate")
        color = (
            "#22c55e"
            if (success or 0) >= 90
            else "#f59e0b"
            if (success or 0) >= 70
            else "#ef4444"
        )
        bar = out.bar((success or 0) / 100, 12, color=color)
        bar.append(
            f" {success if success is not None else '–':>3}%",
            style=color if out.color else "",
        )
        speed = hoster.get("bytes_per_s")
        if speed is None and hoster.get("mbit"):
            speed = hoster["mbit"] * 1_000_000 / 8
        table.add_row(
            hoster.get("hoster") or "?",
            str(hoster.get("ok") or 0),
            out.text(
                (
                    str(hoster.get("failed") or 0),
                    "error" if hoster.get("failed") else "faint",
                )
            ),
            bar,
            rate(speed),
        )
    return table


def cmd_stats(ctx):
    from rich.console import Group

    from ..ui import size

    rng = ctx.args.range
    data = ctx.client.get("history/range", range=rng)
    try:
        overall = ctx.client.get("history/stats")
    except Exception:
        overall = {}
    if ctx.json:
        ctx.out.json({"range": data, "overall": overall})
        return EXIT_OK
    out = ctx.out
    totals = data.get("totals") or {}
    names = {
        "week": "This week",
        "month": "This month",
        "30d": "Last 30 days",
        "all": "All time",
    }
    head = out.text(("History", "title"), out.sep(), (names.get(rng, rng), "brand"))
    if data.get("start"):
        head.append(
            f"  {data['start']} – {data.get('end') or data.get('today')}", style="faint"
        )
    kpis = out.text("")
    kpis.append(f"{totals.get('episodes', 0)}", style="title")
    kpis.append(" episodes   ", style="muted")
    kpis.append(size(totals.get("bytes")), style="title")
    kpis.append("   ", style="muted")
    success = totals.get("rate")
    if success is not None:
        color = "ok" if success >= 90 else "warn" if success >= 70 else "error"
        kpis.append(f"{success} %", style=color)
        kpis.append(" success   ", style="muted")
    if totals.get("failed"):
        kpis.append(f"{totals['failed']}", style="error")
        kpis.append(" failed   ", style="muted")
    if totals.get("retry"):
        kpis.append(f"{totals['retry']}", style="warn")
        kpis.append(" retried", style="muted")
    out.print(head)
    out.print(kpis)
    out.line()
    out.print(chart(out, data))
    hosters = data.get("hosters") or []
    if hosters:
        out.line()
        out.print(out.heading("Hosters"))
        out.print(hosters_table(out, hosters))
    every = (overall or {}).get("total") or {}
    hevc = (overall or {}).get("hevc") or {}
    lines = []
    if every:
        lines.append(
            out.text(
                ("All time  ", "muted"),
                (
                    f"{every.get('episodes', 0)} episodes · {size(every.get('bytes'))}",
                    "",
                ),
                (f"  since {str(every.get('since') or '')[:10]}", "faint"),
                (
                    f"  · {every.get('failed_30d')} failed in 30 days"
                    if every.get("failed_30d")
                    else "",
                    "faint",
                ),
            )
        )
    if hevc.get("files"):
        saved = (hevc.get("saved_mb") or 0) * 1024**2
        lines.append(
            out.text(
                ("HEVC      ", "muted"),
                (f"{hevc['files']} files re-encoded, ", ""),
                (f"{size(saved)} saved", "ok"),
            )
        )
    if lines:
        out.line()
        out.print(Group(*lines))
    return EXIT_OK
