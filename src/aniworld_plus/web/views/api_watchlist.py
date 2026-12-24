"""Watch list endpoints (series waiting for the German dub)."""

from flask import jsonify, request

from .. import watchlist


def register(bp):
    bp.add_url_rule("/watchlist", view_func=watchlist_list)
    bp.add_url_rule("/watchlist", view_func=watchlist_add, methods=["POST"])
    bp.add_url_rule(
        "/watchlist/<int:entry_id>", view_func=watchlist_delete, methods=["DELETE"]
    )
    bp.add_url_rule(
        "/watchlist/<int:entry_id>", view_func=watchlist_change, methods=["PUT"]
    )
    bp.add_url_rule("/watchlist/state", view_func=watchlist_state)
    bp.add_url_rule("/watchlist/check", view_func=watchlist_check, methods=["POST"])


def watchlist_list():
    return jsonify(
        {
            "entries": watchlist.entries(),
            "running": watchlist.is_running(),
            "last_run": watchlist.last_run(),
            "hours": watchlist.CHECK_HOURS,
        }
    )


def watchlist_state():
    url = request.args.get("url", "")
    if not watchlist.supported(url):
        return jsonify({"supported": False, "watched": False})
    entry = watchlist.get(url)
    return jsonify({"supported": True, "watched": bool(entry), "entry": entry})


def watchlist_add():
    data = request.get_json(silent=True) or {}
    url = data.get("series_url")
    if not watchlist.supported(url):
        return jsonify(
            {"error": "Only aniworld.to and s.to series can be watched"}
        ), 400
    if data.get("watched") is False:
        watchlist.remove(series_url=url)
        return jsonify({"watched": False})
    try:
        path_id = data.get("custom_path_id")
        path_id = int(path_id) if path_id not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "custom_path_id must be a number"}), 400
    entry = watchlist.add(
        url,
        title=str(data.get("title") or ""),
        poster_url=str(data.get("poster_url") or ""),
        custom_path_id=path_id,
    )
    watchlist.start_check(entry["id"])
    return jsonify({"watched": True, "entry": entry})


def watchlist_change(entry_id):
    data = request.get_json(silent=True)
    enabled = data.get("meanwhile") if isinstance(data, dict) else None
    if not isinstance(enabled, bool):
        return jsonify({"error": "meanwhile must be true or false"}), 400
    if not watchlist.set_meanwhile(entry_id, enabled):
        return jsonify({"error": "No such entry"}), 404
    if enabled:
        watchlist.start_check(entry_id)
    return jsonify({"ok": True})


def watchlist_delete(entry_id):
    watchlist.remove(entry_id=entry_id)
    return jsonify({"ok": True})


def watchlist_check():
    started = watchlist.start_check()
    return jsonify({"started": started, "running": watchlist.is_running()})
