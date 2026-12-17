"""AutoSync status, exclusions and the manual Sync now trigger."""

import threading

from flask import abort, jsonify, request

from ...logger import get_logger
from .. import autosync, db
from ..settings_store import autosync_enabled

logger = get_logger(__name__)


def register(bp):
    bp.add_url_rule("/autosync/status", view_func=autosync_status)
    bp.add_url_rule("/autosync/run", view_func=autosync_run, methods=["POST"])
    # Homelab: dry run, lists what the next run would queue
    bp.add_url_rule("/autosync/preview", view_func=autosync_preview, methods=["POST"])
    bp.add_url_rule("/autosync/exclusions", view_func=list_exclusions)
    # Homelab: the series Auto-Sync looks after, for the list on its page
    bp.add_url_rule("/autosync/series", view_func=autosync_series)
    bp.add_url_rule("/autosync/exclusions", view_func=add_exclusion, methods=["POST"])
    bp.add_url_rule(
        "/autosync/exclusions/<int:exclusion_id>",
        view_func=delete_exclusion,
        methods=["DELETE"],
    )
    # Used by the download modal, so it stays available to non-admins
    bp.add_url_rule("/autosync/excluded", view_func=exclusion_state)
    bp.add_url_rule(
        "/autosync/excluded", view_func=set_exclusion_state, methods=["POST"]
    )


def _guard():
    if not autosync_enabled():
        abort(404)


def autosync_status():
    _guard()
    return jsonify(autosync.status())


def autosync_run():
    """Kick off a cycle in the background so the request returns immediately."""
    _guard()
    if autosync.is_running():
        return jsonify({"error": "A sync is already running"}), 409

    threading.Thread(
        target=_run_quietly, name="aniworld-autosync-manual", daemon=True
    ).start()
    return jsonify({"ok": True, "started": True})


def autosync_preview():
    _guard()
    try:
        return jsonify(autosync.preview())
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        logger.exception("AutoSync preview failed")
        return jsonify({"error": str(exc)[:200]}), 500


def autosync_series():
    """Homelab: every matched title of the library check, with its cloud state.

    Read-only. Auto-Sync has no list of its own: the library is the list and
    the cloud (an exclusion) switches a series off. So this joins the last
    library check report with what the last Auto-Sync run did per copy and
    where each title's poster comes from.
    """
    from urllib.parse import urlencode

    from .. import completeness, paths

    _guard()
    check = completeness.state()
    report = check.get("report") or {}
    last = autosync.status().get("last_report") or {}
    last_rows = {
        (row.get("series_url"), row.get("where") or ""): row
        for row in last.get("results") or []
        if row.get("series_url")
    }

    posters = {}
    try:
        folders = completeness._title_folders(paths.download_roots())
    except Exception:  # pragma: no cover - posters are a nicety
        folders = []
    separated = paths.lang_separation_enabled()
    for path, label, path_id in folders:
        params = {"folder": path.name}
        if path_id is not None:
            params["path_id"] = path_id
        if separated:
            params["lang_folder"] = path.parent.name
        posters.setdefault(
            (path.name, label or ""), "/api/library/poster?" + urlencode(params)
        )

    # the exclusions are the truth: the report only mirrors the cloud
    excluded = {e["series_url"] for e in db.get_autosync_exclusions()}
    series = []
    for row in report.get("results") or []:
        url = row.get("series_url")
        if not url:
            continue
        where = row.get("where") or ""
        ran = last_rows.get((url, where))
        series.append(
            {
                "folder": row.get("folder"),
                "where": where,
                "title": row.get("matched_title") or row.get("folder"),
                "series_url": url,
                "site": row.get("site"),
                "autosync": url not in excluded,
                "status": row.get("status"),
                "missing": row.get("missing") or 0,
                "waiting": row.get("waiting") or 0,
                "languages": row.get("languages") or [],
                "poster": posters.get((row.get("folder"), where)),
                "last_sync": (
                    {
                        k: ran.get(k)
                        for k in ("status", "episodes", "language", "reason")
                    }
                    if ran
                    else None
                ),
            }
        )
    series.sort(key=lambda item: (str(item["title"] or "").casefold(), item["where"]))
    return jsonify(
        {
            "checked_at": report.get("finished_at"),
            "check_running": bool(check.get("running")),
            "last_run": last.get("finished_at") or last.get("started_at"),
            "series": series,
        }
    )


def _run_quietly():
    try:
        autosync.run_cycle()
    except RuntimeError as exc:
        logger.info("AutoSync manual run skipped: %s", exc)
    except Exception:
        logger.exception("AutoSync manual run failed")


def list_exclusions():
    _guard()
    return jsonify({"exclusions": db.get_autosync_exclusions()})


def add_exclusion():
    _guard()
    data = request.get_json(silent=True) or {}
    series_url = (data.get("series_url") or "").strip()
    if not series_url:
        return jsonify({"error": "series_url is required"}), 400
    db.add_autosync_exclusion(series_url, (data.get("title") or "").strip())
    return jsonify({"ok": True})


def delete_exclusion(exclusion_id):
    _guard()
    db.remove_autosync_exclusion(exclusion_id=exclusion_id)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Download modal checkbox
# ---------------------------------------------------------------------------
def exclusion_state():
    _guard()
    series_url = (request.args.get("url") or "").strip()
    if not series_url:
        return jsonify({"error": "url is required"}), 400
    return jsonify({"excluded": db.is_autosync_excluded(series_url)})


def set_exclusion_state():
    _guard()
    data = request.get_json(silent=True) or {}
    series_url = (data.get("series_url") or "").strip()
    if not series_url:
        return jsonify({"error": "series_url is required"}), 400

    if data.get("excluded"):
        db.add_autosync_exclusion(series_url, (data.get("title") or "").strip())
    else:
        db.remove_autosync_exclusion(series_url=series_url)
    return jsonify({"ok": True})
