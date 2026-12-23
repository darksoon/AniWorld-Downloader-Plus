"""The release calendar of aniworld.to and s.to."""

from flask import jsonify

from .. import release_calendar
from ..media import proxy_image


def register(bp):
    bp.add_url_rule("/calendar", view_func=calendar)


def calendar():
    from .api_notifications import _is_admin

    data = release_calendar.overview(admin=_is_admin())
    for item in data["items"]:
        item["cover"] = proxy_image(item["cover"])
    return jsonify(data)
