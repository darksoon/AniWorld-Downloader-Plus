"""Homelab: download history, statistics and the per-series Telegram switch."""

from flask import jsonify, request

from .. import completeness, history, notify_prefs


def register(bp):
    bp.add_url_rule("/history", view_func=history_list)
    bp.add_url_rule("/history/stats", view_func=history_stats)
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
    return jsonify(
        history.recent(
            limit=limit,
            offset=offset,
            search=args.get("search", "").strip()[:100],
            status=args.get("status", "").strip(),
            series_url=args.get("series_url", "").strip(),
        )
    )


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
