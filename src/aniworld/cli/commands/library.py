"""aniworldplus library: completeness check, missing episodes, file health."""

from __future__ import annotations

import re
import time

from . import EXIT_OK, EXIT_PROBLEM, Abort, UsageError


def register(add, common):
    parser = add(
        "library",
        "check the library for gaps, missing episodes and broken files",
        description="The library check of the web UI: which titles have gaps, "
        "which files are broken.\n\nWithout an action it shows the last report.",
    )
    parser.set_defaults(handler=cmd_status)
    sub = parser.add_subparsers(dest="action", metavar="ACTION")

    def action(name, help_text, handler):
        p = sub.add_parser(
            name,
            help=help_text,
            description=help_text[:1].upper() + help_text[1:],
            parents=[common],
        )
        p.set_defaults(handler=handler)
        return p

    action("status", "summary of the last check (the default)", cmd_status)
    p = action(
        "check",
        "start a check; with --wait follow it (exit 0 complete, 1 gaps)",
        cmd_check,
    )
    p.add_argument(
        "--refresh", action="store_true", help="search and scrape again, skip the cache"
    )
    p.add_argument("--wait", action="store_true", help="wait for the result")
    p.add_argument(
        "--timeout",
        type=float,
        metavar="S",
        help="give up waiting after S seconds (implies --wait)",
    )

    p = action("missing", "titles with missing episodes (exit 1 when any)", cmd_missing)
    p.add_argument("--folder", help="list the episodes of one title folder")

    p = action("queue-missing", "queue the missing episodes", cmd_queue_missing)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--folder", help="one title folder")
    target.add_argument("--all", action="store_true", help="every title in the report")
    p.add_argument("--where", help="library location, when a folder name is ambiguous")

    action("health", "broken and duplicate files from the last check", cmd_health)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
_EP_RE = re.compile(r"/staffel-(\d+)/episode-(\d+)", re.IGNORECASE)
_FILM_RE = re.compile(r"/filme/film-(\d+)", re.IGNORECASE)


def episode_label(url: str) -> str:
    match = _EP_RE.search(url or "")
    if match:
        return f"S{int(match.group(1)):02d}E{int(match.group(2)):02d}"
    match = _FILM_RE.search(url or "")
    if match:
        return f"Film {int(match.group(1))}"
    return url


def compress(urls) -> list[tuple[str, str]]:
    """[(season label, 'E06, E07, E11–E28')] from episode URLs."""
    seasons = {}
    other = []
    for url in urls:
        match = _EP_RE.search(url or "")
        if match:
            seasons.setdefault(int(match.group(1)), []).append(int(match.group(2)))
        else:
            other.append(episode_label(url))
    out = []
    for season in sorted(seasons):
        numbers = sorted(set(seasons[season]))
        ranges = []
        start = prev = numbers[0]
        for number in numbers[1:]:
            if number == prev + 1:
                prev = number
                continue
            ranges.append((start, prev))
            start = prev = number
        ranges.append((start, prev))
        text = ", ".join(
            f"E{a:02d}" if a == b else f"E{a:02d}–E{b:02d}" for a, b in ranges
        )
        out.append((f"Season {season}", text))
    if other:
        out.append(("Other", ", ".join(other)))
    return out


def fetch_state(ctx):
    from ..client import ApiError

    try:
        return ctx.client.get("library/check/status")
    except ApiError as exc:
        if exc.status == 404:
            raise Abort(
                "The library is switched off in the web UI.",
                EXIT_PROBLEM,
                "Turn it on with ANIWORLD_ENABLE_LIBRARY=1.",
            ) from exc
        raise


def _rows(report):
    return [r for r in (report or {}).get("results") or [] if isinstance(r, dict)]


def _title(row):
    return row.get("matched_title") or row.get("folder") or "?"


def _no_report(ctx):
    raise Abort(
        "There is no library check yet.",
        EXIT_PROBLEM,
        "Start one with: aniworldplus library check --wait",
    )


def summary(out, state):
    """The headline of a report: counts as chips."""
    from rich.console import Group

    from ..ui import ago

    report = state.get("report") or {}
    sep = out.sep()
    line = out.text(("Library", "title"), sep)
    line.append(f"{report.get('checked', 0)} titles checked", style="muted")
    line.append(sep[0], style=sep[1])
    line.append(f"checked {ago(report.get('finished_at'))}", style="faint")
    chips = out.text("")
    chips.append_text(out.chip("complete", f"{report.get('complete', 0)} complete"))
    chips.append(" ")
    gaps = report.get("incomplete", 0)
    chips.append_text(out.chip("missing" if gaps else "complete", f"{gaps} with gaps"))
    if report.get("missing_episodes"):
        chips.append(f"  {report['missing_episodes']} episodes missing", style="warn")
    chips.append(" ")
    broken = report.get("problem_titles", 0)
    if broken:
        chips.append_text(out.chip("broken", f"{broken} with file problems"))
        chips.append(" ")
    if report.get("unmatched"):
        chips.append_text(out.chip("unmatched", f"{report['unmatched']} not matched"))
    parts = [line, chips]
    if report.get("waiting_episodes"):
        parts.append(
            out.text(
                (
                    (
                        f"{report['waiting_episodes']} more are online but not yet "
                        "in the folder's language"
                    ),
                    "faint",
                )
            )
        )
    return Group(*parts)


def missing_table(out, rows):
    table = out.table(
        (
            "Title",
            {"ratio": 1, "no_wrap": True, "overflow": "ellipsis", "min_width": 18},
        ),
        (
            "Location",
            {
                "style": "muted",
                "no_wrap": True,
                "overflow": "ellipsis",
                "max_width": 18,
            },
        ),
        ("Have", {"justify": "right", "no_wrap": True}),
        ("Coverage", {"no_wrap": True}),
        ("Missing", {"justify": "right", "style": "warn", "no_wrap": True}),
        expand=True,
    )
    for row in rows:
        have = row.get("have") or 0
        missing = row.get("missing") or 0
        whole = have + missing
        fraction = have / whole if whole else 1
        bar = out.bar(fraction, 16, color="#22c55e" if not missing else None)
        bar.append(f" {fraction * 100:3.0f}%", style="muted" if out.color else "")
        table.add_row(
            _title(row),
            row.get("where") or "",
            f"{have}/{row.get('online_total') or whole}",
            bar,
            str(missing),
        )
    return table


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_status(ctx):
    state = fetch_state(ctx)
    if ctx.json:
        ctx.out.json(state)
        return EXIT_OK
    out = ctx.out
    if state.get("running"):
        progress = state.get("progress") or {}
        out.info(
            f"A check is running ({progress.get('done', 0)}/{progress.get('total') or '?'} folders)."
        )
    if not state.get("report"):
        _no_report(ctx)
    out.print(summary(out, state))
    gaps = [r for r in _rows(state["report"]) if r.get("missing")]
    if gaps:
        out.line()
        out.print(missing_table(out, gaps))
    return EXIT_OK


def _wait(ctx, timeout=None):
    """Poll the status until the run is over; returns the final state."""
    from . import Poller

    out = ctx.out
    started = time.monotonic()
    poller = Poller(out)

    def poll():
        return poller.call(lambda: fetch_state(ctx))

    def over_time():
        return timeout and time.monotonic() - started > timeout

    if not out.animate:
        while True:
            state = poll()
            if not state.get("running"):
                return state
            if over_time():
                raise Abort("Still running, gave up waiting.", EXIT_PROBLEM)
            time.sleep(1.5)

    from rich.live import Live

    def frame(state):
        progress = state.get("progress") or {}
        done, total = progress.get("done", 0), progress.get("total") or 0
        line = out.text(("Checking the library  ", "brand"))
        line.append_text(out.bar(done / total if total else 0, 28))
        line.append(f"  {done}/{total or '?'} folders", style="muted")
        line.append(f"  {int(time.monotonic() - started)} s", style="faint")
        return line

    state = poll()
    with Live(
        frame(state), console=out.console, transient=True, auto_refresh=False
    ) as live:
        while state.get("running"):
            if over_time():
                raise Abort("Still running, gave up waiting.", EXIT_PROBLEM)
            time.sleep(1)
            state = poll()
            live.update(frame(state), refresh=True)
    return state


def cmd_check(ctx):
    from ..client import ApiError

    if ctx.args.timeout is not None:
        if ctx.args.timeout <= 0:
            raise UsageError("--timeout must be more than 0 seconds")
        ctx.args.wait = True
    started = True
    try:
        ctx.client.post("library/check", {"refresh": bool(ctx.args.refresh)})
    except ApiError as exc:
        if exc.status != 409:
            if exc.status == 404:
                fetch_state(ctx)  # raises the friendly "switched off"
            raise
        started = False
        if not ctx.args.wait:
            raise Abort(
                "A check is already running.", EXIT_PROBLEM, "Follow it with --wait."
            ) from exc
    if not ctx.args.wait:
        if ctx.json:
            ctx.out.json(
                {"ok": True, "started": True, "refresh": bool(ctx.args.refresh)}
            )
        else:
            ctx.out.success("Library check started.")
            ctx.out.hint("  follow it with: aniworldplus library check --wait")
        return EXIT_OK
    if not started and not ctx.json:
        ctx.out.info("A check was already running, waiting for it.")
    state = _wait(ctx, ctx.args.timeout)
    report = state.get("report") or {}
    gaps = int(report.get("incomplete") or 0)
    if ctx.json:
        ctx.out.json(state)
        return EXIT_PROBLEM if gaps else EXIT_OK
    if not report:
        _no_report(ctx)
    ctx.out.print(summary(ctx.out, state))
    rows = [r for r in _rows(report) if r.get("missing")]
    if rows:
        ctx.out.line()
        ctx.out.print(missing_table(ctx.out, rows))
        ctx.out.line()
        ctx.out.print(
            ctx.out.text(
                ("queue them: ", "faint"),
                ctx.out.cmd("aniworldplus library queue-missing --all"),
            )
        )
    return EXIT_PROBLEM if gaps else EXIT_OK


def _find_rows(rows, folder, where=None):
    wanted = folder.strip().lower()
    hits = [r for r in rows if str(r.get("folder", "")).lower() == wanted]
    if not hits:
        hits = [
            r
            for r in rows
            if wanted in str(r.get("folder", "")).lower()
            or wanted in str(r.get("matched_title", "")).lower()
        ]
    if where:
        hits = [r for r in hits if (r.get("where") or "").lower() == where.lower()]
    return hits


def cmd_missing(ctx):
    state = fetch_state(ctx)
    report = state.get("report")
    if not report:
        _no_report(ctx)
    rows = _rows(report)
    out = ctx.out
    if ctx.args.folder:
        hits = _find_rows(rows, ctx.args.folder)
        if not hits:
            raise Abort(
                f"No title folder matches '{ctx.args.folder}' in the last check."
            )
        if ctx.json:
            out.json(
                {
                    "titles": [
                        {
                            k: r.get(k)
                            for k in (
                                "folder",
                                "where",
                                "matched_title",
                                "series_url",
                                "have",
                                "online_total",
                                "missing",
                                "missing_episodes",
                                "waiting",
                                "status",
                            )
                        }
                        for r in hits
                    ]
                }
            )
            return EXIT_PROBLEM if any(r.get("missing") for r in hits) else EXIT_OK
        for row in hits:
            missing = row.get("missing_episodes") or []
            head = out.text(
                (_title(row), "title"), out.sep(), (row.get("where") or "", "muted")
            )
            out.print(head)
            if not missing:
                out.print(
                    out.text("  ", out.chip("complete"), ("  nothing missing", "muted"))
                )
                continue
            grid = out.grid({"style": "muted", "no_wrap": True}, {"overflow": "fold"})
            for season, episodes in compress(missing):
                grid.add_row("  " + season, episodes)
            out.print(
                out.text(
                    "  ",
                    out.chip("missing", f"{len(missing)} missing"),
                    (
                        f"  have {row.get('have', 0)} of {row.get('online_total') or '?'}",
                        "muted",
                    ),
                )
            )
            out.print(grid)
            out.print(
                out.text(
                    ("  → ", "faint"),
                    out.cmd(
                        f'aniworldplus library queue-missing --folder "{row.get("folder")}"'
                    ),
                )
            )
            out.line()
        return EXIT_PROBLEM if any(r.get("missing") for r in hits) else EXIT_OK

    gaps = sorted(
        (r for r in rows if r.get("missing")),
        key=lambda r: (-(r.get("missing") or 0), _title(r).lower()),
    )
    if ctx.json:
        out.json(
            {
                "missing_episodes": sum(r.get("missing") or 0 for r in gaps),
                "titles": [
                    {
                        k: r.get(k)
                        for k in (
                            "folder",
                            "where",
                            "matched_title",
                            "series_url",
                            "have",
                            "online_total",
                            "missing",
                            "waiting",
                        )
                    }
                    for r in gaps
                ],
            }
        )
        return EXIT_PROBLEM if gaps else EXIT_OK
    if not gaps:
        out.success(f"Nothing missing in {len(rows)} titles.")
        return EXIT_OK
    total = sum(r.get("missing") or 0 for r in gaps)
    from ..ui import ago

    out.print(
        out.text(
            ("Missing episodes", "title"),
            out.sep(),
            (f"{total} in {len(gaps)} of {len(rows)} titles", "warn"),
            out.sep(),
            (f"checked {ago(report.get('finished_at'))}", "faint"),
        )
    )
    out.line()
    out.print(missing_table(out, gaps))
    out.line()
    out.print(
        out.text(
            ("details: ", "faint"),
            out.cmd('aniworldplus library missing --folder "NAME"'),
            ("   queue all: ", "faint"),
            out.cmd("aniworldplus library queue-missing --all"),
        )
    )
    return EXIT_PROBLEM


def cmd_queue_missing(ctx):
    out = ctx.out
    if ctx.args.folder:
        where = ctx.args.where
        folder = ctx.args.folder
        if where is None:
            state = fetch_state(ctx)
            hits = _find_rows(_rows(state.get("report")), folder)
            exact = [r for r in hits if str(r.get("folder")) == folder] or hits
            if len(exact) == 1:
                folder = exact[0].get("folder")
                where = exact[0].get("where") or None
            elif len(exact) > 1:
                places = ", ".join(
                    f"{r.get('folder')} ({r.get('where')})" for r in exact
                )
                raise UsageError(
                    f"'{folder}' matches several folders: {places}; pass --where"
                )
        body = {"folder": folder}
        if where:
            body["where"] = where
        data = ctx.client.post("library/queue-missing", body, timeout=120)
        if ctx.json:
            out.json(data)
        elif data.get("status") == "queued":
            out.success(
                f"{folder}: {data.get('episodes')} episode(s) queued ({data.get('language') or 'default language'})."
            )
        else:
            out.warn(
                f"{folder}: nothing queued ({data.get('reason') or data.get('status')})."
            )
            if data.get("refreshed"):
                out.hint(
                    "  the report was older than the folder and has been refreshed"
                )
        return EXIT_OK if data.get("status") == "queued" else EXIT_PROBLEM

    overview = ctx.client.get("library/queue-all-missing")
    titles = overview.get("titles") or []
    if not titles:
        if ctx.json:
            out.json({"ok": True, "queued": 0, "titles": 0})
        else:
            out.success("Nothing missing, nothing to queue.")
        return EXIT_OK
    if not ctx.json:
        table = out.table(
            ("Title", {"ratio": 1, "overflow": "ellipsis", "no_wrap": True}),
            ("Location", {"style": "muted"}),
            ("Episodes", {"justify": "right", "style": "warn"}),
            expand=True,
        )
        for title in titles:
            table.add_row(
                title.get("title") or title.get("folder"),
                title.get("where") or "",
                str(title.get("missing")),
            )
        out.print(table)
        if overview.get("skipped"):
            out.hint(
                f"  {overview['skipped']} more titles wait for the next run (limit per run)"
            )
    if not ctx.confirm(
        f"Queue {overview.get('episodes')} episode(s) of {len(titles)} title(s)?"
    ):
        return ctx.declined("Nothing queued.")
    if out.animate:
        with out.console.status("Queueing …", spinner="dots"):
            data = ctx.client.post("library/queue-all-missing", {}, timeout=600)
    else:
        data = ctx.client.post("library/queue-all-missing", {}, timeout=600)
    if ctx.json:
        out.json(data)
    else:
        out.success(
            f"{data.get('queued', 0)} episode(s) of {data.get('titles', 0)} title(s) queued."
        )
        for result in data.get("results") or []:
            if not result.get("queued"):
                out.warn(
                    f"{result.get('folder')}: {result.get('error') or result.get('reason') or 'nothing queued'}"
                )
    failed = [r for r in data.get("results") or [] if r.get("error")]
    return EXIT_PROBLEM if failed else EXIT_OK


def cmd_health(ctx):
    from ..ui import size

    state = fetch_state(ctx)
    report = state.get("report")
    if not report:
        _no_report(ctx)
    rows = [r for r in _rows(report) if r.get("problems")]
    repairs = state.get("repairs") or []
    if ctx.json:
        ctx.out.json(
            {
                "auto_repair": state.get("auto_repair"),
                "repairs": repairs,
                "titles": [
                    {
                        "folder": r.get("folder"),
                        "where": r.get("where"),
                        "title": _title(r),
                        "problems": r.get("problems"),
                    }
                    for r in rows
                ],
            }
        )
        return EXIT_PROBLEM if rows else EXIT_OK
    out = ctx.out
    from ..ui import ago

    head = out.text(
        ("File health", "title"),
        out.sep(),
        (f"checked {ago(report.get('finished_at'))}", "faint"),
        out.sep(),
    )
    head.append_text(
        out.chip(
            "on" if state.get("auto_repair") else "off",
            "auto-repair on" if state.get("auto_repair") else "auto-repair off",
        )
    )
    out.print(head)
    if not rows:
        out.line()
        out.success(f"No broken or duplicate files in {len(_rows(report))} titles.")
    else:
        out.line()
        table = out.table(
            ("Title", {"no_wrap": True, "overflow": "ellipsis", "max_width": 30}),
            ("Episode", {"no_wrap": True}),
            ("Problem", {"no_wrap": True}),
            ("Details", {"ratio": 1, "overflow": "fold", "style": "muted"}),
            expand=True,
        )
        for row in rows:
            first = True
            for problem in row.get("problems") or []:
                kind = problem.get("kind") or "broken"
                if kind == "duplicate":
                    files = problem.get("files") or []
                    detail = "\n".join(
                        f"{f.get('file')} ({size(f.get('size'))})" for f in files
                    )
                else:
                    reason = (problem.get("reason") or "").replace("-", " ")
                    detail = (
                        f"{problem.get('file')}: {reason}"
                        if reason
                        else str(problem.get("file"))
                    )
                table.add_row(
                    _title(row) if first else "",
                    problem.get("episode") or "",
                    out.chip(kind),
                    detail,
                )
                first = False
        out.print(table)
    if repairs:
        out.line()
        out.print(out.heading("Repairs in progress", len(repairs)))
        for repair in repairs:
            out.print(
                out.text(
                    "  ",
                    out.chip("pending"),
                    f"  {repair.get('folder')} {repair.get('episode') or repair.get('file')}",
                )
            )
    return EXIT_PROBLEM if rows else EXIT_OK
