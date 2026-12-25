"""Library endpoints. Each one loads exactly one level of the tree."""

import threading
from urllib.parse import urlencode

from flask import abort, jsonify, request

from ...logger import get_logger
from .. import completeness, library
from ..settings_store import library_enabled
from .api_notifications import _is_admin

logger = get_logger(__name__)


def register(bp):
    bp.add_url_rule("/library/locations", view_func=library_locations)
    bp.add_url_rule("/library/titles", view_func=library_titles)
    bp.add_url_rule("/library/title", view_func=library_title)
    bp.add_url_rule("/library/poster", view_func=library_poster)
    bp.add_url_rule("/library/delete", view_func=delete_library_item, methods=["POST"])
    bp.add_url_rule("/library/check", view_func=library_check, methods=["POST"])
    # Stop a running check, keep what it found so far (#6)
    bp.add_url_rule(
        "/library/check/cancel", view_func=library_check_cancel, methods=["POST"]
    )
    # Cloud or bell for a whole library at once (#3)
    bp.add_url_rule(
        "/library/bulk-toggle", view_func=library_bulk_toggle, methods=["POST"]
    )
    bp.add_url_rule(
        "/library/check/ignore", view_func=library_check_ignore, methods=["POST"]
    )
    bp.add_url_rule("/library/check/status", view_func=library_check_status)
    bp.add_url_rule("/library/watched", view_func=library_watched)
    bp.add_url_rule("/library/check/one", view_func=library_check_one, methods=["POST"])
    bp.add_url_rule(
        "/library/file/ignore", view_func=library_file_ignore, methods=["POST"]
    )
    bp.add_url_rule("/library/series", view_func=library_series)
    bp.add_url_rule("/library/series/titles", view_func=library_series_titles)
    bp.add_url_rule(
        "/library/cache/clear", view_func=library_cache_clear, methods=["POST"]
    )
    bp.add_url_rule("/library/match", view_func=library_match, methods=["POST"])
    bp.add_url_rule(
        "/library/queue-language", view_func=library_queue_language, methods=["POST"]
    )
    bp.add_url_rule(
        "/library/file/delete", view_func=library_file_delete, methods=["POST"]
    )
    bp.add_url_rule("/library/catalog", view_func=library_catalog)
    bp.add_url_rule(
        "/library/match/clear", view_func=library_match_clear, methods=["POST"]
    )
    bp.add_url_rule(
        "/library/autosync", view_func=library_autosync_toggle, methods=["POST"]
    )
    bp.add_url_rule(
        "/library/queue-missing", view_func=library_queue_missing, methods=["POST"]
    )
    bp.add_url_rule("/library/queue-all-missing", view_func=library_missing_overview)
    bp.add_url_rule(
        "/library/queue-all-missing/start",
        view_func=library_queue_all_start,
        methods=["POST"],
    )
    bp.add_url_rule(
        "/library/queue-all-missing/status", view_func=library_queue_all_status
    )
    bp.add_url_rule(
        "/library/queue-all-missing",
        view_func=library_queue_all_missing,
        methods=["POST"],
    )
    bp.add_url_rule(
        "/library/file/repair", view_func=library_file_repair, methods=["POST"]
    )
    bp.add_url_rule(
        "/library/auto-repair", view_func=library_auto_repair, methods=["POST"]
    )


def _guard():
    if not library_enabled():
        abort(404)


def _location_args():
    path_id = request.args.get("path_id", "").strip()
    lang_folder = request.args.get("lang_folder", "").strip() or None
    valid = path_id.isdigit() and len(path_id) < 10  # SQLite: 64-bit numbers only
    return (int(path_id) if valid else None), lang_folder


def library_locations():
    _guard()
    data = library.list_locations()
    if not _is_admin():
        data["locations"] = [{**place, "path": ""} for place in data["locations"]]
    return jsonify(data)


def library_titles():
    _guard()
    path_id, lang_folder = _location_args()
    try:
        return jsonify({"titles": library.list_titles_with_meta(path_id, lang_folder)})
    except library.LibraryError as exc:
        return jsonify({"error": str(exc)}), 400


def library_poster():
    """The poster thumbnail of one title folder (404 if it has none)."""
    from flask import send_file

    from .. import library_poster as posters

    _guard()
    path_id, lang_folder = _location_args()
    folder = request.args.get("folder", "")
    try:
        found = posters.poster_for(folder, path_id, lang_folder)
    except library.LibraryError:
        found = None
    if found is None:
        # cacheable too: the grid would ask again on every repaint otherwise
        response = jsonify({"error": "no poster"})
        response.status_code = 404
        # short: an online poster may arrive in the background meanwhile
        response.headers["Cache-Control"] = "private, max-age=120"
        return response
    # the original only comes back while all thumbnail slots are busy:
    # let the browser ask again soon instead of keeping the big file a day
    is_thumb = posters.THUMB_DIR in found.parents
    max_age = 86400 if is_thumb else 60
    response = send_file(found, max_age=max_age, conditional=True)
    response.headers["Cache-Control"] = f"private, max-age={max_age}"
    return response


def library_title():
    _guard()
    path_id, lang_folder = _location_args()
    folder = request.args.get("folder", "")
    if not folder:
        return jsonify({"error": "folder is required"}), 400
    try:
        return jsonify(library.read_title(folder, path_id, lang_folder))
    except library.LibraryError as exc:
        return jsonify({"error": str(exc)}), 400


def delete_library_item():
    _guard()
    data = request.get_json(silent=True) or {}
    folder = data.get("folder", "")
    if not folder:
        return jsonify({"error": "folder is required"}), 400

    # Only an omitted selection means the whole movie season.
    movie_id = data.get("movie_id")
    single_movie = (
        "movie_id" in data
        or "movie_path" in data
        or (data.get("season") == "movie" and "episode" in data)
    )
    if single_movie and (not isinstance(movie_id, str) or not movie_id):
        return jsonify({"error": "Reload the library to get a valid movie_id."}), 400

    try:
        deleted = library.delete(
            folder,
            season=data.get("season"),
            episode=data.get("episode"),
            movie_id=movie_id,
            custom_path_id=data.get("custom_path_id"),
            lang_folder=data.get("lang_folder"),
            file_path=data.get("file_path"),
        )
    except library.LibraryError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "deleted": deleted})


# ---------------------------------------------------------------------------
# Completeness check (issue #405): read-only, never downloads
# ---------------------------------------------------------------------------
def library_check():
    """Start a background pass that reports which episodes are missing online.

    ``refresh`` in the JSON body bypasses the cache and re-scrapes.
    """
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Content-Type must be application/json"}), 415
    if completeness.is_running():
        return jsonify({"error": "A completeness check is already running"}), 409

    data = request.get_json(silent=True) or {}
    refresh = _truthy(data.get("refresh"))
    # Check only some libraries; "default" is the default download dir
    raw = data.get("path_ids")
    path_ids = None
    if isinstance(raw, list) and raw:
        try:
            path_ids = [None if v in (None, "", "default") else int(v) for v in raw]
        except (TypeError, ValueError):
            return jsonify({"error": "path_ids must be numbers"}), 400

    completeness.mark_started()
    threading.Thread(
        target=completeness.run_started,
        args=(refresh, path_ids),
        name="aniworld-completeness",
        daemon=True,
    ).start()
    return jsonify({"ok": True, "started": True, "refresh": refresh})


def _sent_as_json():
    """Whether the request declares JSON, even with an empty body.

    The app-wide check only looks at requests that carry a body, and these
    endpoints take none, so a plain cross-site form could otherwise start a
    library-wide scrape. A browser only sends this header from our own pages.
    """
    return (request.content_type or "").startswith("application/json")


def _truthy(value):
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def library_check_cancel():
    _guard()
    return jsonify({"ok": True, "cancelled": completeness.cancel_check()})


def library_bulk_toggle():
    """The cloud or the bell for every matched title of one library."""
    _guard()
    data = _json_body()
    kind = data.get("kind")
    if kind not in ("cloud", "bell"):
        return jsonify({"error": "kind must be cloud or bell"}), 400
    where = data.get("where")
    enabled = data.get("enabled")
    if not isinstance(enabled, bool) or (
        where is not None and not isinstance(where, str)
    ):
        return jsonify(
            {"error": "enabled must be true/false, where a library name"}
        ), 400
    rows = (completeness.state().get("report") or {}).get("results") or []
    if where is not None:
        rows = [r for r in rows if (r.get("where") or "") == where]
    count = completeness.set_many(rows, kind, enabled)
    return jsonify({"ok": True, "changed": count})


def library_check_status():
    _guard()
    from ..settings_store import autosync_enabled

    data = completeness.state()
    data["autosync_enabled"] = autosync_enabled()
    return jsonify(data)


def library_watched():
    """Series somebody watched in Jellyfin lately, by folder name."""
    from .. import jellyfin_watch

    _guard()
    return jsonify(jellyfin_watch.watched(fresh=request.args.get("fresh") == "1"))


def library_check_one():
    """Check only one title afresh (series page button), synchronously."""
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Content-Type must be application/json"}), 415
    data = request.get_json(silent=True) or {}
    folder = str(data.get("folder") or "").strip()
    where = str(data.get("where") or "").strip()
    if not folder:
        return jsonify({"error": "folder is required"}), 400
    try:
        row = completeness.check_one(folder, where)
    except RuntimeError:
        return jsonify({"error": "A completeness check is already running"}), 409
    except Exception:  # network or parser trouble
        logger.exception("Checking one title failed")
        return jsonify({"error": "Could not check this title (see log)"}), 502
    if row is None:
        return jsonify({"error": "Folder not found"}), 404
    return jsonify({"ok": True, "row": row})


def library_series():
    """One report row with what its series page needs. Read-only.

    Adds what the row itself does not carry: the episode numbers on disk, the
    waiting and not-yet-aired episode URLs (from the coverage cache, if it
    still matches the files) and where the poster thumbnail comes from.
    """
    _guard()
    folder = request.args.get("folder", "").strip()
    where = request.args.get("where", "").strip()
    if not folder:
        return jsonify({"error": "folder is required"}), 400
    row = completeness._report_row(folder, where)
    if row is None:
        # not an error for the page: it shows a friendly empty state
        return jsonify({"row": None, "running": completeness.is_running()})

    from .. import db, paths
    from ..media import episode_files_in_folder

    present, waiting, unreleased, poster, folder_path = [], [], [], None, None
    files = {}
    episode_languages, queue_states = {}, {}
    for path, label, path_id in completeness._title_folders(paths.download_roots()):
        if path.name != folder or (label or "") != where:
            continue
        try:
            have = episode_files_in_folder(path)
        except OSError:
            have = {}
        present = sorted([season, episode] for season, episode in have)
        # file names per episode, shown on hover (#20)
        for (season, episode), found in have.items():
            names = [f.name for f in found if hasattr(f, "name")]
            if names:
                files[f"{season}:{episode}"] = sorted(names)
        folder_path = str(path)
        params = {"folder": folder}
        if path_id is not None:
            params["path_id"] = path_id
        if paths.lang_separation_enabled():
            params["lang_folder"] = path.parent.name
        poster = "/api/library/poster?" + urlencode(params)
        if row.get("series_url"):
            try:
                queue_states = db.episode_queue_states(row["series_url"], path_id)
            except Exception:  # best-effort, the page works without it
                queue_states = {}
        if row.get("series_url") and have:
            try:
                cached = db.completeness_cached_coverage(
                    row["series_url"], completeness._have_signature(have), None
                )
            except Exception:  # best-effort read, the page works without it
                cached = None
            if cached and isinstance(cached[1], dict):
                _loadable, waiting, unreleased = completeness.split_by_language(
                    cached[1], row.get("languages") or []
                )
                # the languages each missing episode is out in, for the flags
                episode_languages = {
                    url: sorted(labels) for url, labels in cached[1].items() if labels
                }
        break
    return jsonify(
        {
            "row": row,
            "present": present,
            "waiting_episodes": waiting,
            "unreleased_episodes": unreleased,
            "episode_languages": episode_languages,
            "queue_states": queue_states,
            "poster": poster,
            "folder_path": folder_path if _is_admin() else None,
            "files": files,
            "repairs": [
                r
                for r in completeness.pending_repairs()
                if r.get("folder") == folder and (r.get("where") or "") == where
            ],
            "running": completeness.is_running(),
        }
    )


def library_series_titles():
    """The episode titles of one report row's series. Read-only.

    {"titles": {season: {episode: {"de", "en", "title"}}}}, where ``title`` is
    the one in the UI language (``lang``), else the other. Kept on disk per
    series for a week, so only the first visit loads the season pages. When
    loading fails the page just shows no titles.
    """
    _guard()
    folder = request.args.get("folder", "").strip()
    where = request.args.get("where", "").strip()
    lang = "de" if request.args.get("lang", "").strip().lower() == "de" else "en"
    if not folder:
        return jsonify({"error": "folder is required"}), 400
    row = completeness._report_row(folder, where)
    series_url = (row or {}).get("series_url")
    if not series_url:
        return jsonify({"titles": {}})
    try:
        raw = completeness.episode_titles(series_url)
    except Exception as exc:  # network or parser trouble: the page goes on without
        logger.info("Episode titles for %s failed: %s", series_url, exc)
        return jsonify({"titles": {}, "error": "Could not load the titles"}), 502
    titles = {}
    for season, episodes in raw.items():
        if not isinstance(episodes, dict):
            continue
        for number, entry in episodes.items():
            title = completeness.pick_title(entry, lang)
            if title:
                titles.setdefault(str(season), {})[str(number)] = {
                    "de": entry.get("de"),
                    "en": entry.get("en"),
                    "title": title,
                }
    return jsonify({"titles": titles})


def library_cache_clear():
    """Drop the completeness-check cache so the next run searches and scrapes."""
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Content-Type must be application/json"}), 415
    completeness.clear_cache()
    return jsonify({"ok": True})


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _text(data, key, limit=500):
    value = data.get(key)
    return value.strip()[:limit] if isinstance(value, str) else ""


def library_catalog():
    """Suggestions from the local aniworld.to catalogue while typing a match."""
    _guard()
    from .. import catalog

    keyword = request.args.get("q", "").strip()[:200]
    return jsonify({"results": catalog.search(keyword)})


def library_file_delete():
    """Delete one file the check reported as broken or duplicate."""
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Send JSON"}), 415
    data = _json_body()
    folder = _text(data, "folder")
    name = data.get("file") if isinstance(data.get("file"), str) else ""
    if not folder or not name:
        return jsonify({"error": "folder and file are required"}), 400
    try:
        path = completeness.delete_reported_file(folder, _text(data, "where"), name)
    except completeness.StaleReport as exc:
        return jsonify({"error": str(exc)}), 409
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except OSError as exc:
        return jsonify({"error": f"Could not delete: {exc.strerror or exc}"}), 500
    return jsonify({"ok": True, "deleted": path})


def library_file_repair():
    """Download one file again that the check reported as broken."""
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Send JSON"}), 415
    data = _json_body()
    folder = _text(data, "folder")
    name = data.get("file") if isinstance(data.get("file"), str) else ""
    if not folder or not name:
        return jsonify({"error": "folder and file are required"}), 400
    try:
        result = completeness.repair_reported_file(folder, _text(data, "where"), name)
    except completeness.StaleReport as exc:
        return jsonify({"error": str(exc)}), 409
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except OSError as exc:
        return jsonify(
            {"error": f"Could not move the file: {exc.strerror or exc}"}
        ), 500
    except Exception:  # network or parser trouble on the series page
        logger.exception("Loading the series page failed")
        return jsonify(
            {"error": "Could not load the series (network or site error, see log)"}
        ), 502
    return jsonify({"ok": True, **result})


def library_file_ignore():
    """Stop reporting one file as broken, or report it again (#22)."""
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Send JSON"}), 415
    data = _json_body()
    folder = _text(data, "folder")
    name = data.get("file") if isinstance(data.get("file"), str) else ""
    if not folder or not name:
        return jsonify({"error": "folder and file are required"}), 400
    try:
        completeness.ignore_reported_file(
            folder, _text(data, "where"), name, bool(data.get("ignore", True))
        )
    except LookupError:
        return jsonify({"error": "This file can not be ignored (check again)"}), 404
    return jsonify({"ok": True, **completeness.state()})


def library_auto_repair():
    """Switch the automatic re-download of broken files on or off."""
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Content-Type must be application/json"}), 415
    data = _json_body()
    completeness.set_auto_repair(bool(data.get("enabled")))
    return jsonify({"ok": True, "auto_repair": completeness.auto_repair_enabled()})


def library_missing_overview():
    """What "queue everything missing" would queue."""
    _guard()
    return jsonify(completeness.missing_overview())


def library_queue_all_missing():
    """Queue the missing episodes of every title in the report."""
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Content-Type must be application/json"}), 415
    if completeness.is_running():
        return jsonify({"error": "A check is running, try again when it is done"}), 409
    try:
        return jsonify({"ok": True, **completeness.queue_all_missing()})
    except RuntimeError:
        return jsonify({"error": "Already queueing"}), 409


def library_queue_all_start():
    """The same as library_queue_all_missing, in the background.

    Answers at once; /library/queue-all-missing/status shows the progress.
    ``titles``, a list of {"folder", "where"}, limits it to those.
    """
    _guard()
    if not _sent_as_json():
        return jsonify({"error": "Content-Type must be application/json"}), 415
    if completeness.is_running():
        return jsonify({"error": "A check is running, try again when it is done"}), 409
    data = request.get_json(silent=True)
    only = None
    if data is not None and not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object"}), 400
    if data and "titles" in data:
        # Never fall back to "everything" when the selection is unusable
        only = _picked_titles(data["titles"])
        if not only:
            return jsonify({"error": "titles must name at least one folder"}), 400
    try:
        return jsonify(completeness.start_queue_all_missing(only)), 202
    except RuntimeError:
        return jsonify({"error": "Already queueing"}), 409


def _picked_titles(value):
    """{(folder, where), ...} of a selection, None when it is not one."""
    if not isinstance(value, list):
        return None
    picked = set()
    for entry in value:
        if not isinstance(entry, dict):
            return None
        folder, where = entry.get("folder"), entry.get("where") or ""
        if not isinstance(folder, str) or not folder or not isinstance(where, str):
            return None
        picked.add((folder, where))
    return picked


def library_queue_all_status():
    _guard()
    return jsonify(completeness.queue_all_status())


def library_match():
    """Tie a library folder to a series by hand (the check's "match" action)."""
    _guard()
    data = _json_body()
    folder, url = _text(data, "folder"), _text(data, "series_url")
    if not folder or not url:
        return jsonify({"error": "folder and series_url are required"}), 400
    if "/" in folder or folder in (".", ".."):
        return jsonify({"error": "Not a folder name"}), 400
    try:
        from ...providers import resolve_provider

        provider = resolve_provider(url)
    except Exception:
        provider = None
    pattern = getattr(provider, "series_pattern", None)
    if (
        provider is None
        or provider.series_cls is None
        or pattern is None
        or not pattern.fullmatch(url.rstrip("/"))
    ):
        return jsonify({"error": "Not a series URL this app supports"}), 400
    from .. import db

    previous = db.get_folder_match(folder)
    series_url = completeness.set_match(folder, url, _text(data, "title"))
    # A link to a page the site does not have (a typo, a made-up slug) would
    # leave the title on "error": put the old match back and say so (#15)
    row = completeness._report_row(folder, _text(data, "where"))
    if row and row.get("status") == "error" and "404" in str(row.get("reason") or ""):
        if previous:
            db.set_folder_match(folder, previous["series_url"], previous["title"])
        else:
            db.remove_folder_match(folder)
        completeness._refresh_row(folder)
        return jsonify({"error": "not_found", "series_url": series_url}), 404
    return jsonify({"ok": True, "series_url": series_url})


def library_match_clear():
    _guard()
    folder = _text(_json_body(), "folder")
    if not folder:
        return jsonify({"error": "folder is required"}), 400
    completeness.clear_match(folder)
    return jsonify({"ok": True})


def library_autosync_toggle():
    """The cloud: AutoSync on or off for one series."""
    _guard()
    data = _json_body()
    url = _text(data, "series_url")
    if not url:
        return jsonify({"error": "series_url is required"}), 400
    try:
        from ...providers import normalize_url, resolve_provider

        resolve_provider(url)
        url = normalize_url(url)
    except Exception:
        return jsonify({"error": "Not a series URL this app supports"}), 400
    enabled = data.get("enabled") is True
    completeness.set_autosync(url, enabled, _text(data, "title"))
    return jsonify({"ok": True, "enabled": enabled})


def library_queue_missing():
    """Queue the missing episodes of one folder right away."""
    _guard()
    data = _json_body()
    folder = _text(data, "folder")
    if not folder:
        return jsonify({"error": "folder is required"}), 400
    from .. import autosync

    try:
        episodes = data.get("episodes")
        if episodes is not None:
            if not isinstance(episodes, list) or not all(
                isinstance(url, str) for url in episodes
            ):
                return jsonify({"error": "episodes must be a list of URLs"}), 400
            if not episodes:
                return jsonify({"error": "no episodes picked"}), 400
        row = autosync.queue_missing(folder, _text(data, "where") or None, episodes)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception:  # network or parser trouble on the series page
        logger.exception("Loading the series page failed")
        return jsonify(
            {"error": "Could not load the series (network or site error, see log)"}
        ), 502
    refreshed = False
    if row.get("status") != "queued":
        # Nothing was queued although the report listed episodes, so
        # the report is older than the folder. Show the folder as it is now.
        try:
            completeness._refresh_row(folder, _text(data, "where") or None)
            refreshed = True
        except Exception:
            pass
    return jsonify(
        {
            "ok": True,
            "refreshed": refreshed,
            **{k: row.get(k) for k in ("status", "episodes", "language", "reason")},
        }
    )


def library_queue_language():
    """Queue picked episodes in another language ("dub pending" ones, #13)."""
    _guard()
    data = _json_body()
    folder, language = _text(data, "folder"), _text(data, "language")
    episodes = data.get("episodes")
    if not folder or not language:
        return jsonify({"error": "folder and language are required"}), 400
    if (
        not isinstance(episodes, list)
        or not episodes
        or not all(isinstance(u, str) for u in episodes)
    ):
        return jsonify({"error": "episodes must be a non-empty list of URLs"}), 400
    from .. import autosync

    try:
        row = autosync.queue_in_language(
            folder, _text(data, "where") or None, episodes, language
        )
    except ValueError:
        return jsonify({"error": "Unknown language"}), 400
    except LookupError as exc:
        # only our own fixed texts go out, never an exception's details
        known = {
            "This folder is not matched to a series yet",
            "No such folder in the library",
        }
        text = str(exc)
        message = next((k for k in known if k == text), "No such folder in the library")
        return jsonify({"error": message}), 404
    return jsonify({"ok": True, **row})


def library_check_ignore():
    """Ignore (or un-ignore) episodes of one folder, then refresh its row."""
    from .. import ignored_episodes

    _guard()
    data = request.get_json(silent=True) or {}
    urls = data.get("episodes")
    if (
        not isinstance(urls, list)
        or not urls
        or not all(isinstance(url, str) for url in urls)
    ):
        return jsonify({"error": "episodes must be a non-empty list of URLs"}), 400
    count = ignored_episodes.set_ignored(urls, bool(data.get("ignore", True)))
    folder = data.get("folder")
    if isinstance(folder, str) and folder:
        completeness._refresh_row(folder, data.get("where") or None)
    return jsonify({"ignored": count, **completeness.state()})
