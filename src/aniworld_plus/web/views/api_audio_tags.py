"""Endpoints for audio tracks without a language."""

from flask import jsonify, request

from .. import audio_tags, paths
from .api_upgrades import _poster


def register(bp):
    bp.add_url_rule("/audio-tags", view_func=audio_tags_list)
    bp.add_url_rule("/audio-tags/check", view_func=audio_tags_check, methods=["POST"])
    bp.add_url_rule("/audio-tags/stop", view_func=audio_tags_stop, methods=["POST"])
    bp.add_url_rule("/audio-tags/apply", view_func=audio_tags_apply, methods=["POST"])
    bp.add_url_rule("/audio-tags/undo", view_func=audio_tags_undo, methods=["POST"])


def audio_tags_list():
    data = audio_tags.report()
    roots = paths.download_roots()
    separated = paths.lang_separation_enabled()
    for entry in data["titles"] + data["written"]:
        entry["poster"] = _poster(entry.pop("path"), roots, separated)
    return jsonify(data)


def audio_tags_check():
    return jsonify({"started": audio_tags.start_check()})


def audio_tags_stop():
    audio_tags.stop()
    return jsonify({"ok": True})


def _bad_request(text):
    return jsonify({"error": text}), 400


def _titles(kind):
    data = request.get_json(silent=True)
    titles = data.get("titles") if isinstance(data, dict) else None
    if not titles or not isinstance(titles, kind):
        return None
    return titles if all(isinstance(title, str) for title in titles) else None


def audio_tags_apply():
    titles = _titles(dict)
    if titles is None:
        return _bad_request("titles must map names to languages")
    if any(
        code is not None and code not in audio_tags.LANGUAGES
        for code in titles.values()
    ):
        return _bad_request("Unknown language")
    return jsonify({"started": audio_tags.apply(titles)})


def audio_tags_undo():
    titles = _titles(list)
    if titles is None:
        return _bad_request("titles must be a list of names")
    return jsonify({"started": audio_tags.undo(titles)})
