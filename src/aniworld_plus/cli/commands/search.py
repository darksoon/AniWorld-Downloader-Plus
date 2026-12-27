"""aniworldplus search: a site search on this machine, no web UI needed."""

from __future__ import annotations

from . import EXIT_OK, EXIT_PROBLEM, UsageError

DEFAULT_SITES = ("aniworld",)
ALL_SITES = (
    *("aniworld", "sto", "megakino", "filmpalast", "filmo", "mediathek"),
    "mangafire",
)
SITE_ALIASES = {
    "aw": "aniworld",
    "s.to": "sto",
    "serienstream": "sto",
    "bs": "burningseries",
    "bs.to": "burningseries",
    "hanime": "htv",
}


def _positive_int(value):
    import argparse

    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not a whole number") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def register(add, common):
    p = add(
        "search",
        "search a site for a title",
        description="Search one or more sites from this machine.\n\n"
        "sites: aniworld, sto, megakino, filmpalast, filmo, mediathek,\n"
        "mangafire, archive, kinox, burningseries, moflix, htv, hentaitv, hentaihaven; 'all' = "
        + ", ".join(ALL_SITES),
    )
    p.add_argument("term", nargs="+", metavar="TERM")
    p.add_argument(
        "--site",
        action="append",
        metavar="SITE",
        help="site to search, repeatable (default aniworld)",
    )
    p.add_argument(
        "--limit",
        type=_positive_int,
        default=25,
        metavar="N",
        help="results per site (at least 1)",
    )
    p.set_defaults(handler=cmd_search)


def sites_from(values):
    from ...web import sitesearch

    known = sitesearch.SITE_SEARCH
    picked = []
    for value in values or DEFAULT_SITES:
        for part in str(value).split(","):
            name = SITE_ALIASES.get(part.strip().lower(), part.strip().lower())
            if not name:
                continue
            if name == "all":
                picked.extend(ALL_SITES)
                continue
            if name not in known:
                raise UsageError(
                    f"unknown site '{part}': use one of {', '.join(sorted(known))}"
                )
            picked.append(name)
    return list(dict.fromkeys(picked))


def run_search(term, sites, limit):
    """{"results": [...], "errors": {site: message}}"""
    from ...web import sitesearch

    results = []
    errors = {}
    for site in sites:
        try:
            hits = sitesearch.search(site, term, raise_errors=True)
        except Exception as exc:
            errors[site] = _friendly(exc)
            continue
        for hit in hits[:limit]:
            results.append(
                {"site": site, "title": hit.get("title"), "url": hit.get("url")}
            )
    return {"results": results, "errors": errors}


def _friendly(exc) -> str:
    name = type(exc).__name__
    text = str(exc).strip()
    if (
        "connect" in name.lower()
        or "timeout" in name.lower()
        or "resolve" in text.lower()
    ):
        return "site not reachable"
    return (text or name)[:120]


def cmd_search(ctx):
    term = " ".join(ctx.args.term).strip()
    if not term:
        raise UsageError("search term is empty")
    sites = sites_from(ctx.args.site)
    out = ctx.out
    if out.animate:
        with out.console.status(
            f"Searching {', '.join(sites)} for “{term}” …", spinner="dots"
        ):
            data = run_search(term, sites, ctx.args.limit)
    else:
        data = run_search(term, sites, ctx.args.limit)
    results, errors = data["results"], data["errors"]
    if ctx.json:
        out.json({"term": term, "sites": sites, **data})
        return EXIT_OK if results else EXIT_PROBLEM
    for site, message in errors.items():
        out.warn(f"{site}: {message}")
    if not results:
        out.error(f"Nothing found for “{term}”.")
        return EXIT_PROBLEM
    table = out.table(
        ("#", {"justify": "right", "style": "faint"}),
        ("Title", {"style": "title", "ratio": 1, "overflow": "fold", "min_width": 16}),
        ("Site", {"style": "key", "no_wrap": True}),
        ("URL", {"style": "muted", "overflow": "fold"}),
        expand=True,
    )
    for index, hit in enumerate(results, start=1):
        table.add_row(str(index), hit["title"] or "?", hit["site"], hit["url"] or "")
    out.print(table)
    out.print(
        out.text(
            ("queue one: ", "faint"),
            out.cmd("aniworldplus queue add URL"),
            ("   watch/download classic: ", "faint"),
            out.cmd("aniworld URL"),
        )
    )
    return EXIT_OK
