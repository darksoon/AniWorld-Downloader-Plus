"""HTML pages."""

import platform
from pathlib import Path

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from ... import addons
from ...config import ANIWORLD_CONFIG_DIR, LANG_LABELS
from .. import calendar_feed as feed
from .. import db, paths, settings_store, sitesearch, theming
from ..media import WORKING_PROVIDERS

bp = Blueprint("pages", __name__)

# Language options per site. AniWorld and SerienStream are the only ones with subs.
STO_LANGUAGES = {"1": "German Dub", "3": "German Sub", "2": "English Dub"}
MEGAKINO_LANGUAGES = {"1": "German Dub"}


@bp.route("/favicon.ico")
def favicon():
    return send_from_directory(
        Path(current_app.root_path) / "static", "favicon.png", mimetype="image/png"
    )


@bp.route("/custom.css")
def custom_css():
    """The instance wide theme, served as its own stylesheet.

    Not linked from the login or setup pages, so a theme can never restyle the
    form people type their password into.
    """
    return _themed_response(theming.read(), "text/css")


@bp.route("/custom.frag")
def custom_shader():
    """The theme's fragment shader. GLSL only, never executed on the server."""
    return _themed_response(theming.read_shader(), "text/plain")


def _themed_response(text, mimetype):
    response = Response(text, mimetype=mimetype)
    # The link carries a content hash, so a cached copy is always the right one
    # and a save shows up immediately under a new URL.
    response.headers["Cache-Control"] = (
        "public, max-age=31536000, immutable" if text else "no-store"
    )
    return response


@bp.route("/")
def index():
    from ..auth import get_current_user

    user = get_current_user() if current_app.config.get("AUTH_ENABLED") else None
    own = db.get_own_defaults(user["id"]) if user else {}
    return render_template(
        "index.html",
        own_path_id=own.get("path_id"),
        lang_labels=LANG_LABELS,
        sto_lang_labels=STO_LANGUAGES,
        megakino_lang_labels=MEGAKINO_LANGUAGES,
        supported_providers=WORKING_PROVIDERS,
        default_language=own.get("language") or settings_store.default_language(),
        show_all_languages=settings_store.show_all_languages(),
        english_sub_disabled=settings_store.english_sub_disabled(),
        sites=settings_store.enabled_sites(),
        genre_sites=sitesearch.GENRE_SITES,
        addon_sites=addons.sites(),
    )


@bp.route("/queue")
def queue():
    return render_template("queue.html")


@bp.route("/library")
def library():
    if not settings_store.library_enabled():
        abort(404)
    return render_template("library.html")


@bp.route("/series")
def series():
    """One title of the completeness report (folder + where)."""
    if not settings_store.library_enabled():
        abort(404)
    return render_template("series.html")


@bp.route("/autosync")
def autosync():
    if not settings_store.autosync_enabled():
        abort(404)
    return render_template(
        "autosync.html", lang_separation=paths.lang_separation_enabled()
    )


@bp.route("/watchlist")
def watchlist():
    """The watch list is a tab of the improve page now; old links keep working."""
    return redirect(url_for("pages.improve") + "#waiting")


@bp.route("/improve")
def improve():
    """What the collection still needs: gaps, better copies, dubs to come."""
    return render_template("improve.html")


@bp.route("/calendar")
def calendar():
    """What comes out when on aniworld.to and s.to."""
    return render_template("calendar.html")


@bp.route("/calendar/<token>.ics")
def calendar_feed(token):
    """The dates of the own series for a calendar app; the token is the key."""
    if not feed.valid(token):
        abort(404)
    language = request.args.get("language", "")
    if language not in feed.FILTERS:
        abort(400)
    response = Response(
        feed.build(language, settings_store.ui_language()),
        content_type="text/calendar; charset=utf-8",
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.route("/requests")
def requests_page():
    """Download requests: users ask, admins decide."""
    return render_template("requests.html")


@bp.route("/history")
def history():
    """Download history and statistics."""
    return render_template("history.html")


@bp.route("/settings")
def settings():
    return render_template(
        "settings.html", env_path=_display_env_path(), addon_sites=addons.sites()
    )


def _display_env_path():
    """Show the .env location, shortened to ~/ where that makes sense."""
    env_path = ANIWORLD_CONFIG_DIR / ".env"
    if platform.system() == "Windows":
        return str(env_path)
    try:
        return f"~/{env_path.relative_to(Path.home())}"
    except ValueError:
        return str(env_path)
