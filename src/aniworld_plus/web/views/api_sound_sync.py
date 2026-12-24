"""Endpoints for audio tracks that do not run in time with each other."""

from flask import jsonify, request

from .. import paths, sound_sync
from .api_upgrades import _poster


def register(bp):
    bp.add_url_rule("/sound-sync", view_func=sound_sync_list)
    for name, view in (
        ("check", sound_sync_check),
        ("stop", sound_sync_stop),
        ("apply", sound_sync_apply),
        ("undo", sound_sync_undo),
    ):
        bp.add_url_rule(f"/sound-sync/{name}", view_func=view, methods=["POST"])


def sound_sync_list():
    data = sound_sync.report()
    roots = paths.download_roots()
    separated = paths.lang_separation_enabled()
    for entry in data["titles"] + data["moved"]:
        entry["poster"] = _poster(entry.pop("path"), roots, separated)
    return jsonify(data)


def sound_sync_check():
    return jsonify({"started": sound_sync.start_check()})


def sound_sync_stop():
    sound_sync.stop()
    return jsonify({"ok": True})


def _body():
    data = request.get_json(silent=True)
    return data.get("titles") if isinstance(data, dict) else None


def sound_sync_apply():
    titles = _body()
    if (
        not isinstance(titles, dict)
        or not titles
        or not all(isinstance(first, bool) for first in titles.values())
    ):
        return jsonify({"error": "titles must map names to true or false"}), 400
    return jsonify({"started": sound_sync.apply(titles)})


def sound_sync_undo():
    titles = _body()
    if (
        not isinstance(titles, list)
        or not titles
        or not all(isinstance(title, str) for title in titles)
    ):
        return jsonify({"error": "titles must be a list of names"}), 400
    return jsonify({"started": sound_sync.undo(titles)})
