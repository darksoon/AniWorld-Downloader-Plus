"""Film series of the library and the parts that are missing."""

from flask import jsonify, request

from .. import film_series


def register(bp):
    bp.add_url_rule("/library/film-series", view_func=film_series_list)
    bp.add_url_rule(
        "/library/film-series/check", view_func=film_series_check, methods=["POST"]
    )
    bp.add_url_rule(
        "/library/film-series/hide", view_func=film_series_hide, methods=["POST"]
    )


def film_series_list():
    language = "de" if request.args.get("lang") == "de" else "en"
    return jsonify(film_series.overview(language))


def film_series_check():
    return jsonify({"started": film_series.start_refresh()})


def film_series_hide():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    series_id = data.get("id")
    if not isinstance(series_id, str) or not film_series.hide(
        series_id, bool(data.get("hidden", True))
    ):
        return jsonify({"error": "Unknown film series."}), 404
    return jsonify({"ok": True})
