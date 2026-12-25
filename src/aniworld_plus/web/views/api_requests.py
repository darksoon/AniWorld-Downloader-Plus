"""Download requests: list, approve, decline, withdraw."""

from flask import abort, current_app, jsonify, request

from .. import apikeys
from .. import requests as download_requests


def register(bp):
    bp.add_url_rule("/requests", view_func=requests_list)
    bp.add_url_rule("/requests/count", view_func=requests_count)
    bp.add_url_rule(
        "/requests/<int:request_id>/approve",
        view_func=requests_approve,
        methods=["POST"],
    )
    bp.add_url_rule(
        "/requests/<int:request_id>/decline",
        view_func=requests_decline,
        methods=["POST"],
    )
    bp.add_url_rule(
        "/requests/<int:request_id>", view_func=requests_withdraw, methods=["DELETE"]
    )


def _me():
    """(user or None, is_admin). Without a login everybody is the admin."""
    if not current_app.config.get("AUTH_ENABLED"):
        return None, True
    key = apikeys.current()
    if key is not None:
        # a key stands for no user: only an admin key may see or decide requests
        if key["scope"] != "admin":
            abort(403)
        return None, True
    from ..auth import get_current_user

    user = get_current_user()
    if not user:
        abort(401)
    return user, user.get("role") == "admin"


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def requests_list():
    user, admin = _me()
    mine = request.args.get("scope") == "mine" or not admin
    status = request.args.get("status") or None
    if status not in (None, *download_requests.STATUSES):
        return jsonify({"error": "unknown status"}), 400
    rows = download_requests.listing(
        user_id=user["id"] if (mine and user) else None, status=status
    )
    return jsonify(
        {
            "requests": rows,
            "admin": admin,
            "limit": download_requests.weekly_limit(),
            "used": download_requests.used_this_week(user["id"]) if user else 0,
            "people": [] if mine else download_requests.people(),
        }
    )


def requests_count():
    user, admin = _me()
    if admin:
        return jsonify({"pending": download_requests.pending_count()})
    rows = (
        download_requests.listing(user_id=user["id"], status="pending") if user else []
    )
    return jsonify({"pending": len(rows)})


def _admin_name():
    user, _admin = _me()
    return (user or {}).get("username") or "admin"


def requests_approve(request_id):
    data = _body()
    change = "custom_path_id" in data
    path_id = data.get("custom_path_id")
    if path_id not in (None, ""):
        try:
            path_id = int(path_id)
        except (TypeError, ValueError):
            return jsonify({"error": "custom_path_id must be a number"}), 400
    else:
        path_id = None
    seen = data.get("episodes")
    if seen is not None and type(seen) is not int:
        return jsonify({"error": "episodes must be a number"}), 400
    try:
        queue_id = download_requests.approve(
            request_id,
            _admin_name(),
            custom_path_id=path_id,
            change_path=change,
            seen=seen,
        )
    except download_requests.RequestError as exc:
        return jsonify({"error": download_requests.public_error(exc)}), 409
    return jsonify({"queue_id": queue_id})


def requests_decline(request_id):
    reason = _body().get("reason") or ""
    if not isinstance(reason, str):
        return jsonify({"error": "reason must be text"}), 400
    try:
        download_requests.decline(request_id, _admin_name(), reason)
    except download_requests.RequestError as exc:
        return jsonify({"error": download_requests.public_error(exc)}), 409
    return jsonify({"ok": True})


def requests_withdraw(request_id):
    user, admin = _me()
    try:
        if admin and (request.args.get("any") == "1" or not user):
            download_requests.remove(request_id)
        else:
            download_requests.withdraw(request_id, user["id"])
    except download_requests.RequestError as exc:
        return jsonify({"error": download_requests.public_error(exc)}), 409
    return jsonify({"ok": True})
