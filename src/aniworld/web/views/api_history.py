"""Homelab: download history, statistics and the per-series Telegram switch."""

from flask import jsonify, request

from .. import completeness, history, notify_prefs


def register(bp):
    bp.add_url_rule("/history", view_func=history_list)
    bp.add_url_rule("/history/stats", view_func=history_stats)
    bp.add_url_rule("/history/range", view_func=history_range)
    bp.add_url_rule("/history/episode", view_func=history_episode)
    bp.add_url_rule(
        "/library/notify", view_func=library_notify_toggle, methods=["POST"]
    )


def history_list():
    args = request.args
    try:
        limit = int(args.get("limit", 50))
        offset = int(args.get("offset", 0))
    except ValueError:
        return jsonify({"error": "limit/offset must be numbers"}), 400
    data = history.recent(
        limit=limit,
        offset=offset,
        search=args.get("search", "").strip()[:100],
        status=args.get("status", "").strip(),
        series_url=args.get("series_url", "").strip(),
    )
    _add_posters(data["items"])
    return jsonify(data)


def _add_posters(items):
    """Homelab: the library poster URL of each row's title folder, if any."""
    from .. import paths
    from ..settings_store import library_enabled

    if not items or not library_enabled():
        return
    try:
        roots = paths.download_roots()
        separated = paths.lang_separation_enabled()
    except Exception:  # pragma: no cover - a poster must never break the list
        return
    by_series = None
    for row in items:
        query = history.poster_query(
            row.get("path"), roots, separated, paths.ALL_LANG_FOLDERS
        )
        if not query and row.get("series_url"):
            if by_series is None:
                by_series = _report_posters(roots, separated)
            query = by_series.get(str(row["series_url"]).rstrip("/"))
        row["poster_url"] = f"/api/library/poster?{query}" if query else None


def _report_posters(roots, separated):
    from .. import completeness, paths

    try:
        report = completeness.state().get("report") or {}
    except Exception:  # pragma: no cover - best effort
        return {}
    return history.series_poster_queries(
        report.get("results"), roots, separated, paths.ALL_LANG_FOLDERS
    )


def history_range():
    return jsonify(history.range_stats(request.args.get("range", "week").strip()))


def history_stats():
    try:
        weeks = int(request.args.get("weeks", 8))
    except ValueError:
        weeks = 8
    return jsonify(history.stats(weeks))


def history_episode():
    url = request.args.get("url", "").strip()
    if not url:
        return jsonify({"error": "url missing"}), 400
    return jsonify({"items": history.for_episode(url)})


def library_notify_toggle():
    data = request.get_json(silent=True) or {}
    url = data.get("series_url")
    if not isinstance(url, str) or not url.strip():
        return jsonify({"error": "series_url missing"}), 400
    on = bool(data.get("enabled"))
    notify_prefs.set_on(url, on)
    completeness.set_notify(url, on)
    return jsonify({"series_url": url, "enabled": on})
