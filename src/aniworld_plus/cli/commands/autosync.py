"""aniworldplus autosync: status, a run now, and the dry run."""

from __future__ import annotations

from . import EXIT_OK, EXIT_PROBLEM, Abort


def register(add, common):
    parser = add(
        "autosync",
        "AutoSync status, run it now or preview the next run",
        description="AutoSync looks for new episodes of the titles in the library.\n\n"
        "Without an action it shows the status.",
    )
    parser.set_defaults(handler=cmd_status)
    sub = parser.add_subparsers(dest="action", metavar="ACTION")
    for name, help_text, handler in (
        ("status", "schedule, last and next run (the default)", cmd_status),
        ("run", "start a run now", cmd_run),
        ("preview", "what the next run would queue, queues nothing", cmd_preview),
    ):
        p = sub.add_parser(
            name,
            help=help_text,
            description=help_text[:1].upper() + help_text[1:],
            parents=[common],
        )
        p.set_defaults(handler=handler)


def _get(ctx, method, path, **kwargs):
    from ..client import ApiError

    try:
        return getattr(ctx.client, method)(path, **kwargs)
    except ApiError as exc:
        if exc.status == 404:
            raise Abort(
                "AutoSync is switched off in the web UI.",
                EXIT_PROBLEM,
                "Turn it on in the settings or with ANIWORLD_ENABLE_AUTOSYNC=1.",
            ) from exc
        raise


STATUS_LABELS = {
    "queued": ("would-queue", "queued"),
    "would-queue": ("would-queue", "would queue"),
    "up-to-date": ("up-to-date", "up to date"),
    "error": ("error", "error"),
    "skipped": ("skipped", "skipped"),
}


def results_table(out, rows):
    table = out.table(
        (
            "Title",
            {"ratio": 1, "no_wrap": True, "overflow": "ellipsis", "min_width": 16},
        ),
        (
            "Location",
            {
                "style": "muted",
                "no_wrap": True,
                "overflow": "ellipsis",
                "max_width": 20,
            },
        ),
        ("Status", {"no_wrap": True}),
        ("Episodes", {"justify": "right"}),
        ("Note", {"style": "muted", "overflow": "fold", "max_width": 40}),
        expand=True,
    )
    order = {"queued": 0, "would-queue": 0, "error": 1, "skipped": 2, "up-to-date": 3}
    for row in sorted(
        rows, key=lambda r: (order.get(r.get("status"), 2), str(r.get("title")).lower())
    ):
        status = row.get("status") or "?"
        chip, label = STATUS_LABELS.get(status, (status, status.replace("-", " ")))
        table.add_row(
            row.get("title") or "?",
            row.get("where") or "",
            out.chip(chip, label),
            str(row.get("episodes") or "") if row.get("episodes") else "",
            row.get("reason") or "",
        )
    return table


def cmd_status(ctx):
    from ..ui import ago, local_time

    data = _get(ctx, "get", "autosync/status")
    report = data.get("last_report") or {}
    code = EXIT_PROBLEM if report.get("error") else EXIT_OK
    if ctx.json:
        ctx.out.json(data)
        return code
    out = ctx.out
    enabled = data.get("enabled")
    state = (
        out.chip("running", "running")
        if data.get("running")
        else out.chip("on" if enabled else "off", "on" if enabled else "off")
    )
    rows = [
        ("state", state),
        ("schedule", data.get("schedule") or data.get("interval") or "–"),
        ("only new", "yes" if data.get("new_only") else "no, fills gaps too"),
        (
            "last run",
            f"{ago(data.get('last_run'))}  ({local_time(data.get('last_run'))})"
            if data.get("last_run")
            else "never",
        ),
        (
            "next run",
            f"{ago(data.get('next_run'))}  ({local_time(data.get('next_run'))})"
            if data.get("next_run")
            else "–",
        ),
    ]
    if report:
        summary = f"{report.get('checked', 0)} titles checked, {report.get('queued', 0)} queued"
        if report.get("error"):
            summary += f", error: {report['error']}"
        rows.append(("last result", summary))
    out.print(out.panel(out.kv(rows), "AutoSync"))
    results = report.get("results") or []
    if results:
        out.line()
        out.print(results_table(out, results))
    return code


def cmd_run(ctx):
    from ..client import ApiError

    try:
        data = _get(ctx, "post", "autosync/run")
    except ApiError as exc:
        if exc.status == 409:
            raise Abort("A sync is already running.", EXIT_PROBLEM) from exc
        raise
    if ctx.json:
        ctx.out.json(data)
    else:
        ctx.out.success("AutoSync started.")
        ctx.out.hint("  see the result with: aniworldplus autosync status")
    return EXIT_OK


def cmd_preview(ctx):
    out = ctx.out
    if out.animate:
        with out.console.status(
            "Asking the sites what is new … (this can take a while)", spinner="dots"
        ):
            data = _get(ctx, "post", "autosync/preview", timeout=900)
    else:
        data = _get(ctx, "post", "autosync/preview", timeout=900)
    rows = data.get("results") or []
    code = (
        EXIT_PROBLEM
        if any(isinstance(r, dict) and r.get("status") == "error" for r in rows)
        else EXIT_OK
    )
    if ctx.json:
        out.json(data)
        return code
    out.print(
        out.text(
            ("AutoSync preview", "title"),
            out.sep(),
            (f"{data.get('checked', 0)} titles checked", "muted"),
            out.sep(),
            (
                f"{data.get('would_queue', 0)} would queue {data.get('episodes', 0)} episodes",
                "brand",
            ),
        )
    )
    if rows:
        out.line()
        out.print(results_table(out, rows))
    return code
