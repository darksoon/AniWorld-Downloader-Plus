"""Upgrade watch endpoints (a better copy of a film or the dub of an episode)."""

import logging
from pathlib import Path
from urllib.parse import urlencode

from flask import jsonify

from .. import library_upgrades, paths, upgrades
from ..settings_store import library_enabled

logger = logging.getLogger("aniworld")


def register(bp):
    bp.add_url_rule("/upgrades", view_func=upgrades_list)
    bp.add_url_rule("/upgrades/check", view_func=upgrades_check, methods=["POST"])
    bp.add_url_rule(
        "/upgrades/<int:entry_id>/swap", view_func=upgrades_swap, methods=["POST"]
    )
    bp.add_url_rule(
        "/upgrades/<int:entry_id>/dismiss", view_func=upgrades_dismiss, methods=["POST"]
    )
    bp.add_url_rule(
        "/upgrades/<int:entry_id>/watch", view_func=upgrades_watch, methods=["POST"]
    )
    bp.add_url_rule("/upgrades/finished", view_func=upgrades_clear, methods=["DELETE"])


def _poster(path, roots, separated):
    """Where the thumbnail of the file's title folder comes from, or None."""
    path = Path(path)
    best = None
    for _, path_id, root in roots:
        try:
            parts = path.relative_to(root).parts
        except ValueError:
            continue
        # A library inside another one: the deeper root holds the title
        if best is None or len(parts) < len(best[1]):
            best = (path_id, parts)
    if best is None:
        return None
    path_id, parts = best
    lang_folder = parts[0] if separated and len(parts) > 2 else None
    if lang_folder:
        parts = parts[1:]
    if len(parts) < 2:  # the file lies in the library itself, no title folder
        return None
    params = {"folder": parts[0]}
    if path_id is not None:
        params["path_id"] = path_id
    if lang_folder:
        params["lang_folder"] = lang_folder
    return "/api/library/poster?" + urlencode(params)


def _public(entry):
    """An entry for the page; the stored details shrink to what it shows."""
    detail = library_upgrades.detail_of(entry)
    entry = {key: value for key, value in entry.items() if key != "detail"}
    if detail:
        entry["old"] = detail.get("old")
        entry["new"] = detail.get("new")
        entry["reason"] = detail.get("reason")
        entry["search"] = library_upgrades.summary(detail)
        if entry["status"] in ("available", "failed"):
            entry["losses"] = library_upgrades.losses(entry["old"], entry["new"])
    return entry


def upgrades_list():
    rows = []
    roots = paths.download_roots() if library_enabled() else []
    separated = paths.lang_separation_enabled()
    for entry in upgrades.entries():
        rows.append(
            {**_public(entry), "poster": _poster(entry["path"], roots, separated)}
        )
    return jsonify(
        {
            "entries": rows,
            "running": upgrades.is_running(),
            "last_run": upgrades.last_run(),
            "hours": upgrades.CHECK_HOURS,
            "auto": upgrades.auto_swap_enabled(),
            "dubs": upgrades.dub_watch_enabled(),
            "library": library_upgrades.enabled(),
        }
    )


def upgrades_check():
    return jsonify({"started": upgrades.start_check()})


def upgrades_swap(entry_id):
    try:
        queue_id = upgrades.start_swap(entry_id)
    except LookupError as exc:
        logger.info("upgrades: %s", exc)
        return jsonify({"error": upgrades.public_error(exc)}), 409
    return jsonify({"queue_id": queue_id})


def upgrades_dismiss(entry_id):
    try:
        upgrades.dismiss(entry_id)
    except LookupError as exc:
        logger.info("upgrades: %s", exc)
        return jsonify({"error": upgrades.public_error(exc)}), 409
    return jsonify({"ok": True})


def upgrades_watch(entry_id):
    try:
        upgrades.watch_again(entry_id)
    except LookupError as exc:
        logger.info("upgrades: %s", exc)
        return jsonify({"error": upgrades.public_error(exc)}), 409
    return jsonify({"ok": True})


def upgrades_clear():
    return jsonify({"removed": upgrades.forget_finished()})
