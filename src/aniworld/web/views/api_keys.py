"""API key management and the /api/ping identity check."""

from flask import current_app, jsonify, request

from ...logger import get_logger
from .. import apikeys, db
from ..version import get_version

logger = get_logger(__name__)

MAX_EXPIRY_DAYS = 3650


def register(bp):
    bp.add_url_rule("/ping", view_func=ping)
    bp.add_url_rule("/health", view_func=health)
    bp.add_url_rule("/keys", view_func=list_api_keys)
    bp.add_url_rule("/keys", view_func=create_api_key, methods=["POST"])
    bp.add_url_rule("/keys/<int:key_id>", view_func=delete_api_key, methods=["DELETE"])


def _identity():
    """Who is calling and what they may do, for /api/ping."""
    key = apikeys.current()
    if key:
        return {"method": "api_key", "name": key["name"], "scope": key["scope"]}
    if not current_app.config.get("AUTH_ENABLED", False):
        return {"method": "open", "name": None, "scope": "admin"}

    from ..auth import get_current_user

    user = get_current_user()
    if not user:
        return {"method": "none", "name": None, "scope": "read"}
    return {
        "method": "session",
        "name": user["username"],
        "scope": "admin" if user["role"] == "admin" else "write",
    }


def ping():
    """Lets a client confirm its key works and see what it is allowed to do."""
    return jsonify(
        {
            "ok": True,
            "version": get_version(),
            "auth_enabled": current_app.config.get("AUTH_ENABLED", False),
            **_identity(),
        }
    )


def health():
    """Homelab: one answer for the watchdog. 503 when something needs a look.

    The endpoint is public, so it names no titles, paths or URLs. The disks
    come from the background measurement: a stuck mount never blocks it.
    """
    import time

    from .. import db, disk_guard, diskwatch, queue_pause, worker

    problems = []
    alive = worker.is_alive()
    if not alive:
        problems.append("queue worker is not running")

    disks = []
    needed = disk_guard.min_free_bytes()
    measured = diskwatch.snapshot()
    for location in (measured or {}).get("locations", []):
        free = location["free"]
        if free is None or not location["exists"]:
            problems.append(f"storage unavailable: {location['label']}")
        low = bool(needed and free is not None and free < needed)
        disks.append(
            {
                "label": location["label"],
                "free_gb": None if free is None else round(free / 1024**3, 1),
                "low": low,
                "device": location.get("device"),
            }
        )
        if low:
            problems.append(f"low disk space: {location['label']}")

    paused = queue_pause.blocked()
    running = db.get_running()
    # A paused queue keeps its item "running" for hours on purpose
    if running and running.get("started_at") and not paused:
        from datetime import UTC, datetime

        try:
            started = datetime.fromisoformat(running["started_at"]).replace(tzinfo=UTC)
            hours = (datetime.now(UTC) - started).total_seconds() / 3600
            if hours > 6:
                problems.append(
                    f"download running for {hours:.0f} h (queue item {running['id']})"
                )
        except ValueError:
            pass

    from ...playwright.captcha import captcha_holder

    holder = captcha_holder()
    public_holder = None
    if holder:
        held_for = time.time() - holder.get("since", time.time())
        public_holder = {
            "queue_id": holder.get("queue_id"),
            "seconds": round(held_for),
        }
        if holder.get("queue_id") is None and held_for > 120:
            problems.append(
                f"captcha browser held by a web request for {held_for:.0f} s"
            )

    body = {
        "ok": not problems,
        "captcha_holder": public_holder,
        # the throttle "site" is a title, not for a public endpoint
        "queue_pause": (
            {"reason": paused.get("reason"), "until": paused.get("until")}
            if paused
            else None
        ),
        "version": get_version(),
        "worker_alive": alive,
        "queue": db.queue_counts(),
        "disks": disks,
        "disks_measured": measured is not None,
        "problems": problems,
    }
    return jsonify(body), (200 if not problems else 503)


def list_api_keys():
    return jsonify({"keys": db.list_api_keys(), "scopes": list(apikeys.SCOPES)})


def _expiry_days(raw):
    """Returns (days, error). Empty, 0 or missing means the key never expires."""
    if raw in (None, "", 0, "0"):
        return None, None
    try:
        days = int(raw)
    except (TypeError, ValueError):
        return None, "expires_days must be a number"
    if days < 1 or days > MAX_EXPIRY_DAYS:
        return None, f"expires_days must be between 1 and {MAX_EXPIRY_DAYS}"
    return days, None


def create_api_key():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    scope = (data.get("scope") or "write").strip()

    if not name:
        return jsonify({"error": "name is required"}), 400
    if len(name) > 64:
        return jsonify({"error": "name must be at most 64 characters"}), 400
    if scope not in apikeys.SCOPES:
        return jsonify({"error": "scope must be read, write or admin"}), 400

    days, error = _expiry_days(data.get("expires_days"))
    if error:
        return jsonify({"error": error}), 400

    from ..auth import current_username

    raw = apikeys.generate()
    key_id = db.create_api_key(
        name=name,
        key_hash=apikeys.hash_key(raw),
        prefix=raw[: len(apikeys.KEY_PREFIX) + 6],
        scope=scope,
        created_by=current_username(),
        expires_days=days,
    )
    logger.info("Created API key '%s' (%s)", name, scope)

    # The only time the plain key leaves the server, after this only the hash exists
    return jsonify({"id": key_id, "name": name, "scope": scope, "key": raw})


def delete_api_key(key_id):
    if not db.delete_api_key(key_id):
        return jsonify({"error": "Key not found"}), 404
    return jsonify({"ok": True})
