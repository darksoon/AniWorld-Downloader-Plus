"""Download history, statistics and the per-series Telegram switch."""

import re

from flask import jsonify, request

from .. import completeness, history, notify_prefs
from .api_notifications import _is_admin

# A folder of the server up to the end of the line, but no web address
_LOCAL_PATH = re.compile(r"(?<![\w:/.])(?:/(?=[\w.])|[A-Za-z]:\\|\\\\).*")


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
    # SQLite takes 64-bit numbers only; anything larger is out of range anyway
    limit = max(1, min(limit, 1000))
    offset = max(0, min(offset, 10**9))
    data = history.recent(
        limit=limit,
        offset=offset,
        search=args.get("search", "").strip()[:100],
        status=args.get("status", "").strip(),
        series_url=args.get("series_url", "").strip(),
    )
    try:
        history.fill_formats(data["items"])
    except Exception:  # pragma: no cover - a probe must never break the list
        pass
    for row in data["items"]:
        row["format"] = history.format_label(row.get("codec"), row.get("height"))
    _add_places(data["items"])
    _add_queue_settings(data["items"])
    _hide_paths(data["items"])
    return jsonify(data)


def _hide_paths(items):
    """Only admins see where files are, error texts can name a folder as well."""
    if _is_admin():
        return
    for row in items:
        row["path"] = None
        if row.get("error"):
            # Folders have spaces: nobody can tell where one ends in a sentence
            row["error"] = _LOCAL_PATH.sub("…", row["error"])


def _add_places(items):
    """Poster URL and library title folder (folder, where) per row."""
    from .. import paths
    from ..settings_store import library_enabled

    for row in items:
        row["poster_url"] = None
        row["library"] = None
    if not items or not library_enabled():
        return
    try:
        roots = paths.download_roots()
        separated = paths.lang_separation_enabled()
    except Exception:  # pragma: no cover - a poster must never break the list
        return
    by_series = None
    for row in items:
        place = history.library_place(
            row.get("path"), roots, separated, paths.ALL_LANG_FOLDERS
        )
        if not place and row.get("series_url"):
            if by_series is None:
                by_series = _report_places(roots, separated)
            place = history.pick_place(
                by_series.get(str(row["series_url"]).rstrip("/")),
                row.get("language") or "",
            )
        if place:
            row["poster_url"] = f"/api/library/poster?{place['query']}"
            row["library"] = {"folder": place["folder"], "where": place["where"]}


def _report_places(roots, separated):
    from .. import completeness, paths

    try:
        report = completeness.state().get("report") or {}
    except Exception:  # pragma: no cover - best effort
        return {}
    return history.series_places(
        report.get("results"), roots, separated, paths.ALL_LANG_FOLDERS
    )


def _add_queue_settings(items):
    """Provider and target path of the queue item a row came from.

    "Download again" outside the library queues the episode the way it was
    queued the first time. None when that queue item is gone.
    """
    from .. import db

    ids = sorted({row["queue_id"] for row in items if row.get("queue_id")})
    found = {}
    if ids:
        try:
            with db.session() as conn:
                marks = ",".join("?" * len(ids))
                for r in conn.execute(
                    "SELECT id, provider, custom_path_id FROM download_queue"
                    f" WHERE id IN ({marks})",
                    ids,
                ):
                    found[r["id"]] = {
                        "provider": r["provider"],
                        "custom_path_id": r["custom_path_id"],
                    }
        except Exception:  # pragma: no cover - best effort
            found = {}
    for row in items:
        row["queued_with"] = found.get(row.get("queue_id"))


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
    items = history.for_episode(url)
    _hide_paths(items)
    return jsonify({"items": items})


def library_notify_toggle():
    data = request.get_json(silent=True) or {}
    url = data.get("series_url")
    if not isinstance(url, str) or not url.strip():
        return jsonify({"error": "series_url missing"}), 400
    on = bool(data.get("enabled"))
    notify_prefs.set_on(url, on)
    completeness.set_notify(url, on)
    return jsonify({"series_url": url, "enabled": on})
