"""Download queue and captcha endpoints."""

import json
import re
import threading
from functools import wraps

from flask import Response, current_app, jsonify, request

from ...logger import get_logger
from .. import captcha_push, db, portions, queue_pause, settings_store, worker
from ..media import SELF_HOSTED_LANGUAGES, mangafire_format
from ..settings_store import english_sub_disabled
from .api_notifications import _is_admin

logger = get_logger(__name__)


def register(bp):
    bp.add_url_rule("/download", view_func=start_download, methods=["POST"])
    bp.add_url_rule("/download/size", view_func=download_size)
    bp.add_url_rule("/queue", view_func=list_queue)
    bp.add_url_rule("/queue/counts", view_func=queue_counts)
    bp.add_url_rule("/queue/completed", view_func=clear_completed, methods=["DELETE"])
    bp.add_url_rule("/queue/<int:queue_id>", view_func=remove_item, methods=["DELETE"])
    bp.add_url_rule(
        "/queue/<int:queue_id>/cancel", view_func=cancel_item, methods=["POST"]
    )
    bp.add_url_rule(
        "/queue/<int:queue_id>/force-cancel",
        view_func=force_cancel_item,
        methods=["POST"],
    )
    bp.add_url_rule("/queue/<int:queue_id>/move", view_func=move_item, methods=["POST"])
    bp.add_url_rule(
        "/queue/<int:queue_id>/retry", view_func=retry_item, methods=["POST"]
    )
    bp.add_url_rule(
        "/queue/<int:queue_id>/unpark", view_func=unpark_item, methods=["POST"]
    )
    bp.add_url_rule("/queue/pause", view_func=pause_state)
    bp.add_url_rule("/queue/pause", view_func=pause_update, methods=["POST"])
    bp.add_url_rule(
        "/queue/<int:queue_id>/resume",
        view_func=resume_failed,
        methods=["POST"],
    )
    bp.add_url_rule("/captcha/<int:queue_id>/screenshot", view_func=captcha_screenshot)
    bp.add_url_rule("/captcha/<int:queue_id>/status", view_func=captcha_status)
    bp.add_url_rule(
        "/captcha/<int:queue_id>/click", view_func=captcha_click, methods=["POST"]
    )
    # "Skip for now" in the viewer parks the episode right away
    bp.add_url_rule(
        "/captcha/<int:queue_id>/skip", view_func=captcha_skip, methods=["POST"]
    )


_enqueue_lock = threading.Lock()


_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ()+_-]{0,39}")


def download_size():
    """What an episode of a series usually takes, and the room at the target."""
    from .. import disk_guard, diskwatch, history, paths

    url = request.args.get("url", "")
    if not url:
        return jsonify({"error": "url is required"}), 400
    path_id = request.args.get("custom_path_id", type=int)
    try:
        usual = history.usual_size(url)
    except ValueError:
        usual = None
    target = str(paths.base_for(path_id))
    # The last measurement: a request never waits for a disk itself
    known = (diskwatch.snapshot() or {}).get("locations") or []
    free = next((d.get("free") for d in known if str(d["path"]) == target), None)
    if free is not None:
        free = max(0, free - disk_guard.min_free_bytes())
    return jsonify({"episode": usual, "free": free})


def start_download():
    data = request.get_json(silent=True) or {}
    episodes = data.get("episodes") or []
    if not episodes or not isinstance(episodes, list):
        return jsonify({"error": "episodes list is required"}), 400

    language = data.get("language", "German Dub")
    provider = data.get("provider", "VOE")
    # Both end up in folder names (language folders): plain short words only
    for value in (language, provider):
        if not isinstance(value, str) or not _PLAIN.fullmatch(value):
            return jsonify({"error": "invalid language or provider"}), 400
    if len(episodes) > 5000:
        return jsonify({"error": "too many episodes in one request"}), 400
    # Self-hosted sites only carry English Sub, the setting would lock them out
    if (
        language == "English Sub"
        and provider not in SELF_HOSTED_LANGUAGES
        and english_sub_disabled()
    ):
        return jsonify({"error": "English Sub downloads are disabled"}), 403

    if provider == "MangaFire":
        episodes = _tag_mangafire(episodes, data.get("mangafire_format"))

    if not isinstance(data.get("series_url", ""), str):
        return jsonify({"error": "series_url must be a URL"}), 400
    if not isinstance(data.get("title", ""), (str, type(None))):
        return jsonify({"error": "title must be text"}), 400
    if not all(
        isinstance(e, str) or (isinstance(e, dict) and isinstance(e.get("url"), str))
        for e in episodes
    ):
        return jsonify({"error": "episodes must be URLs"}), 400

    from .. import requests as download_requests

    if not _is_admin():
        pages = [data.get("series_url") or "", *map(download_requests._key, episodes)]
        if not all(settings_store.url_enabled(page) for page in pages):
            return jsonify({"error": "This site is switched off"}), 403

    try:
        custom_path_id = data.get("custom_path_id")
        custom_path_id = (
            int(custom_path_id) if custom_path_id not in (None, "") else None
        )
    except (TypeError, ValueError):
        return jsonify({"error": "custom_path_id must be a number"}), 400

    # A user without the auto-approve permission asks an admin first
    from ..auth import get_current_user

    user = get_current_user() if current_app.config.get("AUTH_ENABLED") else None
    if user and download_requests.must_request(user):
        try:
            request_id = download_requests.create(user, data, episodes)
        except download_requests.RequestError as exc:
            limited = str(exc).startswith(("Limit", "At most"))
            return jsonify(
                {"error": download_requests.public_error(exc)}
            ), 429 if limited else 400
        row = download_requests.get(request_id)
        through = bool(row and row["decided_by"] == download_requests.BY_ITSELF)
        return jsonify({"requested": request_id, "queued": 0, "through": through}), 202

    with _enqueue_lock:
        return _enqueue(data, episodes, language, provider, custom_path_id)


def enqueue_request(data, username):
    """Queue an approved request's stored download data. Returns the queue id."""
    from .. import requests as download_requests

    episodes = data.get("episodes") or []
    try:
        custom_path_id = data.get("custom_path_id")
        custom_path_id = (
            int(custom_path_id) if custom_path_id not in (None, "") else None
        )
    except (TypeError, ValueError):
        custom_path_id = None
    with _enqueue_lock:
        response = _enqueue(
            data,
            episodes,
            data.get("language", "German Dub"),
            data.get("provider", "VOE"),
            custom_path_id,
            username=username,
        )
    body = (
        response[0].get_json() if isinstance(response, tuple) else response.get_json()
    )
    if not body or not body.get("queue_id"):
        raise download_requests.RequestError(
            "These episodes are already in the queue"
            if body and body.get("error") == "already_queued"
            else "The request could not be queued"
        )
    return body["queue_id"]


def _enqueue(data, episodes, language, provider, custom_path_id, username=None):
    """Check for duplicates and insert under one lock, so two tabs cannot both pass."""
    from ...providers import normalize_url

    # A double click or a second tab must not queue the same episodes twice
    active = db.active_episode_urls(
        data.get("series_url", ""), language, custom_path_id
    )
    skipped = 0
    if active:
        fresh = [
            e
            for e in episodes
            if normalize_url(e.get("url") if isinstance(e, dict) else e) not in active
        ]
        skipped = len(episodes) - len(fresh)
        episodes = fresh
        if not episodes:
            return (
                jsonify(
                    {
                        "error": "already_queued",
                        "message": "These episodes are already in the queue",
                        "skipped": skipped,
                    }
                ),
                409,
            )

    from ..auth import current_username

    queue_id = db.add_to_queue(
        title=data.get("title", "Unknown"),
        # Stored normalized, like AutoSync does, so the duplicate check
        # and the per-series Telegram mute see one form of the URL
        series_url=normalize_url(data.get("series_url", "") or ""),
        episodes=episodes,
        language=language,
        provider=provider,
        username=username or current_username(),
        custom_path_id=custom_path_id,
    )
    worker.ensure_started()
    return jsonify({"queue_id": queue_id, "queued": len(episodes), "skipped": skipped})


def _tag_mangafire(episodes, requested_format):
    """MangaFire needs the output format stored per queued chapter or volume."""
    output = requested_format or mangafire_format()
    tagged = []
    for entry in episodes:
        if isinstance(entry, dict):
            tagged.append({**entry, "mangafire_format": output})
        else:
            tagged.append({"url": entry, "mangafire_format": output})
    return tagged


# What ?status= accepts: a real status, or one of the two groups.
_STATUS_FILTERS = frozenset(
    ("queued", "running", "completed", "failed", "cancelled", "active", "finished")
)
_SORTS = frozenset(("smart", "newest", "oldest", "title"))

# Passing any of these switches the response to a page of the queue.
_PAGE_ARGS = ("limit", "offset", "status", "q", "sort")


def list_queue():
    """The queue, whole or a page of it.

    Without any query parameters this returns every row, which is what the
    documented API has always done and what scripts expect. Pass any of the
    paging parameters and you get one page plus the totals the pager needs.
    Paged rows leave out `episodes`, the largest column by far and one the list
    never displays; fetch the queue unpaged if you need it.
    """
    from ...models.common.common import get_ffmpeg_progress

    args = request.args
    if args.get("view") == "1":  # the queue page itself, not a script
        captcha_push.watching()
    if not any(arg in args for arg in _PAGE_ARGS):
        items = db.get_queue()
        _hide_folders(items)
        return jsonify({"items": items, "ffmpeg_progress": get_ffmpeg_progress()})

    status = args.get("status") or None
    if status and status not in _STATUS_FILTERS:
        return jsonify({"error": f"unknown status filter: {status}"}), 400

    sort = args.get("sort") or "smart"
    if sort not in _SORTS:
        return jsonify({"error": f"unknown sort: {sort}"}), 400

    try:
        limit = int(args.get("limit", 25))
        offset = int(args.get("offset", 0))
    except ValueError:
        return jsonify({"error": "limit and offset must be whole numbers"}), 400
    limit = min(limit, 1000)
    offset = min(offset, 10**9)  # SQLite takes 64-bit numbers only
    if limit < 1 or offset < 0:
        return jsonify(
            {"error": "limit must be positive and offset cannot be negative"}
        ), 400
    limit = min(limit, db.QUEUE_PAGE_MAX)

    items, total = db.get_queue_page(
        status=status,
        search=(args.get("q") or "").strip() or None,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    _hide_folders(items)
    links = _library_links()
    viewer = _viewer()
    waiting = portions.next_times() if any(i.get("parked") for i in items) else {}
    for item in items:
        item["portion_in"] = waiting.get(item["id"])  # seconds, None: only by hand
        item["can_manage"] = _may_manage(viewer, item)
        item["error_summary"] = _error_summary(item.get("errors"))
        item["library"] = _library_link(links, item.get("series_url"))
    return jsonify(
        {
            "items": items,
            "pause": queue_pause.state(),
            "total": total,
            "limit": limit,
            "offset": offset,
            "counts": db.queue_counts(),
            "ffmpeg_progress": get_ffmpeg_progress(),
        }
    )


def _hide_folders(items):
    """Where the libraries lie on the disk is for admins only. In the error
    texts everybody else reads the last part of the path instead."""
    if _is_admin() or not any(item.get("errors") for item in items):
        return
    from .. import paths

    folders = set()
    for _name, _path_id, root in paths.download_roots():
        folders.update((root, *root.parents))
    names = [
        (json.dumps(str(folder))[1:-1], json.dumps(folder.name)[1:-1])
        for folder in folders
        if folder.name
    ]
    names.sort(key=lambda pair: len(pair[0]), reverse=True)
    for item in items:
        for folder, name in names:
            if item.get("errors"):
                item["errors"] = item["errors"].replace(folder, name)


_library_cache = {"key": None, "links": {}}


def _library_links():
    """Series URL -> (folder, where) from the last library check.

    Only URLs that the check matched to exactly one library folder are kept, so
    the queue never links to the wrong title. Read-only; the URLs are only
    normalized again when a row of the report changed.
    """
    from ...providers import normalize_url
    from .. import completeness

    with completeness._state_lock:
        if completeness._state["report"] is None and not completeness._state["running"]:
            completeness._state["report"] = completeness._load_report()
        rows = tuple(
            (row.get("series_url"), row.get("folder"), row.get("where") or "")
            for row in ((completeness._state.get("report") or {}).get("results") or [])
            if isinstance(row, dict)
        )
    if rows == _library_cache["key"]:
        return _library_cache["links"]

    seen = {}
    for url, folder, where in rows:
        if not url or not folder:
            continue
        try:
            key = normalize_url(url)
        except Exception as exc:
            logger.debug("queue: library link skipped for %s: %s", url, exc)
            continue
        seen.setdefault(key, set()).add((folder, where))
    links = {
        key: next(iter(places)) for key, places in seen.items() if len(places) == 1
    }
    _library_cache.update(key=rows, links=links)
    return links


def _library_link(links, series_url):
    """{"folder", "where"} of a queue row's title in the library, or None."""
    if not series_url or not links:
        return None
    from ...providers import normalize_url

    try:
        place = links.get(normalize_url(series_url))
    except Exception:
        return None
    if not place:
        return None
    return {"folder": place[0], "where": place[1]}


def _error_summary(raw):
    """Cause and next step for a row's errors."""
    import json

    from .. import error_explain

    try:
        errors = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return None
    if not errors or not isinstance(errors, list):
        return None
    return error_explain.summarize(errors)


def queue_counts():
    """Just the numbers, so the nav badge does not pull the whole queue."""
    return jsonify({"counts": db.queue_counts()})


def _result(ok, error, status=400):
    return (jsonify({"ok": True}), 200) if ok else (jsonify({"error": error}), status)


def _settled(ok, error):
    """A removed or cancelled repair download decides its repair now."""
    if ok:
        worker.settle_repairs_soon()
    return _result(ok, error)


def _viewer():
    """The signed-in user who may only touch own queue items, or None when
    everything is allowed: login off, an API key, or an admin."""
    if not current_app.config.get("AUTH_ENABLED"):
        return None
    from .. import apikeys
    from ..auth import get_current_user

    if apikeys.current() is not None:
        return None
    user = get_current_user()
    return None if user and user.get("role") == "admin" else (user or {})


def _may_manage(viewer, item):
    if viewer is None:
        return True
    return bool(viewer.get("username") and item.get("username") == viewer["username"])


def _own_item(view):
    """Users act on their own downloads only, admins on every one."""

    @wraps(view)
    def wrapper(queue_id):
        viewer = _viewer()
        if viewer is not None:
            item = db.get_queue_item(queue_id)
            if not item or not _may_manage(viewer, item):
                return jsonify({"error": "This is not your download"}), 403
        return view(queue_id)

    return wrapper


@_own_item
def remove_item(queue_id):
    return _settled(*db.remove_from_queue(queue_id))


@_own_item
def cancel_item(queue_id):
    return _settled(*db.cancel_queue_item(queue_id))


@_own_item
def force_cancel_item(queue_id):
    return _settled(*db.cancel_queue_item(queue_id, force=True))


def move_item(queue_id):
    data = request.get_json(silent=True) or {}
    return _result(*db.move_queue_item(queue_id, (data.get("direction") or "").strip()))


def _still_running(queue_id):
    """A force-cancelled item can still be inside the worker for a moment."""
    return worker.current_item_id == queue_id


def _swap_again(queue_id):
    """Answer for an item that was a failed swap, None for any other item."""
    from .. import upgrades

    try:
        new_id = upgrades.retry_swap(queue_id)
    except LookupError as exc:
        return jsonify({"error": upgrades.public_error(exc)}), 409
    return None if new_id is None else jsonify({"ok": True, "queued": 1})


def _cancelled_for_good(queue_id):
    """A user who has to ask first must not undo an admin's cancellation."""
    viewer = _viewer()
    if not viewer:
        return None
    from .. import requests as download_requests

    item = db.get_queue_item(queue_id)
    if (
        item
        and item["status"] == "cancelled"
        and download_requests.must_request(viewer)
    ):
        return jsonify({"error": "This was cancelled, send a new request"}), 403
    return None


@_own_item
def retry_item(queue_id):
    """Re-queue a failed or cancelled item, e.g. after solving the kinox captcha."""
    if _still_running(queue_id):
        return jsonify({"error": "The item is still stopping, try again shortly"}), 409
    refused = _cancelled_for_good(queue_id)
    if refused:
        return refused
    swapped = _swap_again(queue_id)
    if swapped is not None:
        return swapped
    if not db.requeue_item(queue_id):
        return jsonify({"error": "Item not found or not retryable"}), 400
    worker.ensure_started()
    return jsonify({"ok": True})


@_own_item
def resume_failed(queue_id):
    """Download only the episodes that failed in this item again."""
    if _still_running(queue_id):
        return jsonify({"error": "The item is still stopping, try again shortly"}), 409
    refused = _cancelled_for_good(queue_id)
    if refused:
        return refused
    swapped = _swap_again(queue_id)
    if swapped is not None:
        return swapped
    count = db.requeue_failed_episodes(queue_id)
    if not count:
        return jsonify({"error": "Nothing failed in this item"}), 400
    worker.ensure_started()
    return jsonify({"ok": True, "queued": count})


@_own_item
def unpark_item(queue_id):
    """Someone is there to solve the captcha, run the parked item next."""
    if not db.unpark_item(queue_id):
        return jsonify({"error": "This item is not parked"}), 400
    captcha_push.answered()
    worker.ensure_started()
    return jsonify({"ok": True})


def pause_state():
    """Is the queue held back, why and until when."""
    return jsonify(queue_pause.state())


def pause_update():
    """{"paused": bool} for the button, {"window": "HH:MM-HH:MM"|""} for
    the daily window, {"run_now": true} to lift every pause for now."""
    data = request.get_json(silent=True) or {}
    if "window" in data:
        window = data.get("window")
        if not isinstance(window, str) or not queue_pause.valid_window(window.strip()):
            return jsonify({"error": "window must be HH:MM-HH:MM or empty"}), 400
        queue_pause.set_window(window.strip())
    if "paused" in data:
        queue_pause.set_paused(bool(data.get("paused")))
    if data.get("run_now"):
        queue_pause.run_now()
    worker.ensure_started()
    return jsonify(queue_pause.state())


def clear_completed():
    db.clear_completed()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Captcha (the playwright browser is streamed into the queue modal)
# ---------------------------------------------------------------------------
def _captcha_session(queue_id):
    from ...playwright.captcha import _active_sessions, _active_sessions_lock

    with _active_sessions_lock:
        return _active_sessions.get(queue_id)


@_own_item
def captcha_screenshot(queue_id):
    session = _captcha_session(queue_id)
    data = session.get_screenshot() if session else None
    if not data:
        return "", 404
    return Response(
        data,
        mimetype="image/jpeg",
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@_own_item
def captcha_status(queue_id):
    session = _captcha_session(queue_id)
    if not session:
        return jsonify({"active": False})
    body = {"active": True, "done": session.done}
    # When the browser opened for this item, for the "open for" clock
    from ...playwright.captcha import captcha_holder

    holder = captcha_holder() or {}
    if holder.get("queue_id") == queue_id and holder.get("since"):
        body["since"] = holder["since"]
    return jsonify(body)


@_own_item
def captcha_click(queue_id):
    data = request.get_json(silent=True) or {}
    x, y = data.get("x"), data.get("y")
    if x is None or y is None:
        return jsonify({"error": "x and y are required"}), 400
    try:
        x, y = int(x), int(y)
    except (TypeError, ValueError):
        return jsonify({"error": "x and y must be whole numbers"}), 400

    session = _captcha_session(queue_id)
    if not session:
        return jsonify({"error": "No active captcha session"}), 404
    captcha_push.answered()
    session.enqueue_click(x, y)
    return jsonify({"ok": True})


@_own_item
def captcha_skip(queue_id):
    """Give up on the open captcha now. The waiting browser ends its wait on
    its next pass (about half a second) and the worker parks the episode, the
    same as when nobody solves it in time, so the queue goes on."""
    session = _captcha_session(queue_id)
    if not session:
        return jsonify({"error": "No active captcha session"}), 404
    session.abandon()
    return jsonify({"ok": True})
