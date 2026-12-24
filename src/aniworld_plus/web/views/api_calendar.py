"""The release calendar of aniworld.to and s.to."""

from flask import jsonify, url_for

from .. import calendar_feed, release_calendar
from ..media import proxy_image


def register(bp):
    bp.add_url_rule("/calendar", view_func=calendar)
    bp.add_url_rule("/calendar/feed", view_func=calendar_feed_state)
    bp.add_url_rule("/calendar/feed", view_func=calendar_feed_renew, methods=["POST"])
    bp.add_url_rule("/calendar/feed", view_func=calendar_feed_off, methods=["DELETE"])


def calendar():
    from .api_notifications import _is_admin

    data = release_calendar.overview(admin=_is_admin())
    for item in data["items"]:
        item["cover"] = proxy_image(item["cover"])
    return jsonify(data)


def _address(token):
    """The path only: the browser knows best under which name it got here."""
    path = url_for("pages.calendar_feed", token=token) if token else None
    response = jsonify({"path": path})
    response.headers["Cache-Control"] = "no-store"
    return response


def calendar_feed_state():
    return _address(calendar_feed.token())


def calendar_feed_renew():
    return _address(calendar_feed.renew())


def calendar_feed_off():
    calendar_feed.switch_off()
    return _address(None)
