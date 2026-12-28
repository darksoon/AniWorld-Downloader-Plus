"""Flask application factory and server entry point."""

import mimetypes
import os
from urllib.parse import urlparse

from flask import Flask, jsonify, redirect, request, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

from .. import config
from ..logger import get_logger
from . import (
    apikeys,
    autosync,
    backup,
    db,
    diskwatch,
    hostcheck,
    settings_store,
    theming,
    worker,
)
from .version import get_version
from .views import ADMIN_ENDPOINTS, register_blueprints

logger = get_logger(__name__)

DEFAULT_PORT = 8080

# Werkzeug types static files from the stdlib mimetypes table, which is seeded
# from the machine: the registry on Windows, /etc/mime.types elsewhere. Plenty
# of installs have .js mapped to text/plain there, and paired with the nosniff
# header below that makes every browser refuse the scripts and the stylesheet.
# The page then renders as bare HTML with every browse row showing at once and
# no button doing anything, and nothing about it looks like a MIME problem
# because the requests all return 200. Pin the types we serve ourselves.
_STATIC_MIME_TYPES = (
    (".js", "text/javascript"),
    (".mjs", "text/javascript"),
    (".css", "text/css"),
    (".json", "application/json"),
    (".svg", "image/svg+xml"),
    (".webp", "image/webp"),
    (".woff2", "font/woff2"),
    (".webmanifest", "application/manifest+json"),
)


def _register_mime_types():
    """Override whatever the machine thinks these extensions are."""
    for extension, mime in _STATIC_MIME_TYPES:
        mimetypes.add_type(mime, extension)


_register_mime_types()

# Endpoints that must stay reachable without a session.
_PUBLIC_ENDPOINTS = {
    "static",
    "auth.login",
    "auth.logout",
    "auth.setup",
    "auth.oidc_login",
    "auth.oidc_callback",
    # The watchdog asks without a key; no paths or titles of files
    "api.health",
    # Calendar apps cannot sign in: the address holds a secret token
    "pages.calendar_feed",
}


def _apply_base_url(app):
    """Honour ANIWORLD_WEB_BASE_URL so _external URLs work behind a proxy."""
    base_url = os.environ.get("ANIWORLD_WEB_BASE_URL", "").strip().rstrip("/")
    if not base_url:
        return base_url

    parsed = urlparse(base_url)
    scheme = parsed.scheme or "https"
    host = parsed.netloc
    inner = app.wsgi_app

    def middleware(environ, start_response):
        environ["wsgi.url_scheme"] = scheme
        if host:
            environ["HTTP_HOST"] = host
        return inner(environ, start_response)

    app.wsgi_app = middleware
    return base_url


def _session_days():
    """Days without a visit until a new sign-in is needed (1 to 365)."""
    try:
        return min(365, max(1, int(os.getenv("ANIWORLD_WEB_SESSION_DAYS", "1"))))
    except ValueError:
        return 1


def _setup_auth(app, base_url, sso_enabled, force_sso):
    from .auth import (
        _disable_oidc,
        auth_bp,
        get_or_create_secret_key,
        init_oidc,
        refresh_session_role,
    )
    from .throttle import LoginThrottle

    app.secret_key = get_or_create_secret_key()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=base_url.startswith("https"),
        PERMANENT_SESSION_LIFETIME=86400 * _session_days(),
    )

    app.extensions["login_throttle"] = LoginThrottle()

    csrf = CSRFProtect()
    app.register_blueprint(auth_bp)
    csrf.init_app(app)

    @app.errorhandler(CSRFError)
    def csrf_expired(error):
        """A sign-in or setup form left open too long: back to a fresh form
        with a note, instead of a bare "400 Bad Request"."""
        if request.endpoint in ("auth.login", "auth.setup"):
            return redirect(url_for(request.endpoint, expired=1))
        return error

    if sso_enabled:
        init_oidc(app, force_sso=force_sso)
    else:
        _disable_oidc(app)

    @app.before_request
    def force_first_run_setup():
        if request.endpoint in _PUBLIC_ENDPOINTS or apikeys.current():
            return None
        if not app.config.get("FORCE_SSO", False) and not db.has_any_admin():
            return redirect(url_for("auth.setup"))
        return None

    @app.before_request
    def keep_role_fresh():
        return refresh_session_role()

    return csrf


def _must_request(user):
    from . import requests as download_requests

    try:
        return download_requests.must_request(user)
    except Exception:  # a broken lookup never hides the download button
        return False


def _protect_endpoints(app, csrf):
    """Wrap every non-public view with a login (or admin) check."""
    from .auth import admin_required, login_required

    for endpoint, view in list(app.view_functions.items()):
        if endpoint in _PUBLIC_ENDPOINTS:
            continue
        guard = admin_required if endpoint in ADMIN_ENDPOINTS else login_required
        app.view_functions[endpoint] = guard(view)

    # JSON APIs are exempt from CSRF tokens: they require an application/json
    # content type, which a cross-origin form cannot send without a preflight.
    for endpoint, view in app.view_functions.items():
        if endpoint.startswith(("api.", "auth.admin_")):
            csrf.exempt(view)


def create_app(auth_enabled=False, sso_enabled=False, force_sso=False):
    app = Flask(__name__)
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 31536000
    # No request body bigger than this (episode lists, settings, custom CSS)
    app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
    app.config["AUTH_ENABLED"] = auth_enabled

    version = get_version()
    base_url = _apply_base_url(app)
    # Outermost, so it sees the Host header before the base URL rewrites it
    app.wsgi_app = hostcheck.wrap(app.wsgi_app)

    backup.apply_waiting()
    db.init_db()

    # Registered before the auth hooks so a valid key skips the session checks.
    @app.before_request
    def api_key_gate():
        return apikeys.authenticate(ADMIN_ENDPOINTS)

    csrf = None
    if auth_enabled:
        csrf = _setup_auth(app, base_url, sso_enabled, force_sso)

    @app.context_processor
    def inject_globals():
        from .auth import get_current_user

        user = get_current_user() if auth_enabled else None
        return {
            # Without auth everyone is effectively an admin
            "is_admin": (not auth_enabled) or bool(user and user["role"] == "admin"),
            "must_request": bool(auth_enabled and _must_request(user)),
            "app_version": version,
            "auth_enabled": auth_enabled,
            "current_user": user,
            "oidc_enabled": app.config.get("OIDC_ENABLED", False),
            "oidc_display_name": app.config.get("OIDC_DISPLAY_NAME", "SSO"),
            "force_sso": app.config.get("FORCE_SSO", False),
            "ui_language": settings_store.ui_language(),
            # empty when no theme is stored, which is what hides the link
            "custom_css_version": theming.version(),
            "custom_shader_version": theming.shader_version(),
            # themes hang off body[data-page], so it has to name the page
            "page_name": (request.endpoint or "").rsplit(".", 1)[-1],
            "library_enabled": settings_store.library_enabled(),
            "autosync_enabled": settings_store.autosync_enabled(),
            "github_url": f"https://github.com/{config.PROJECT_REPO}",
        }

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        if request.path.startswith("/api/"):
            response.headers.setdefault(
                "Cache-Control", "no-store, no-cache, must-revalidate"
            )
        return response

    def _block_cross_site_reads():
        """API reads that scrape a site (or fetch a given URL) may be heavy:
        an <img> on another website must not set them off."""
        if not request.path.startswith("/api/") or apikeys.current():
            return None
        if request.path == "/api/health":
            return None  # cheap, and read by status pages
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            return jsonify({"error": "Cross-site request blocked"}), 403
        referer = request.headers.get("Referer")
        if referer:
            from urllib.parse import urlsplit

            if urlsplit(referer).netloc != request.host:
                return jsonify({"error": "Cross-site request blocked"}), 403
        return None

    @app.before_request
    def block_cross_site_writes():
        """no writes from other websites.

        The UI runs without a login, so a page open in the same browser could
        otherwise fire body-less POSTs (start a check, retry, cancel). Browsers
        send Sec-Fetch-Site / Origin; scripts with an API key are let through.
        """
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return _block_cross_site_reads()
        if apikeys.current():
            return None
        site = request.headers.get("Sec-Fetch-Site")
        if site is not None:
            if site in ("same-origin", "none"):
                return None
            return jsonify({"error": "Cross-site request blocked"}), 403
        origin = request.headers.get("Origin")
        if origin == "null":
            return jsonify({"error": "Cross-site request blocked"}), 403
        if origin:
            from urllib.parse import urlsplit

            if urlsplit(origin).netloc != request.host:
                return jsonify({"error": "Cross-site request blocked"}), 403
        return None

    @app.before_request
    def require_json_body():
        """Block form-encoded writes to the API so they can't bypass CSRF."""
        if request.method not in ("POST", "PUT", "DELETE"):
            return None
        if not request.path.startswith(("/api/", "/admin/api/")):
            return None
        if not request.content_length:
            return None
        wanted = "application/json"
        if request.endpoint == "api.backup_upload":
            wanted = "application/zip"  # no form can send that either
        if not (request.content_type or "").startswith(wanted):
            return jsonify({"error": f"Content-Type must be {wanted}"}), 415
        return None

    register_blueprints(app)

    if auth_enabled:
        _protect_endpoints(app, csrf)

    _start_background_services()
    return app


def _start_background_services():
    """Start the queue worker and the Discord bot.

    Flask's reloader runs the factory in both the parent and the child process,
    so in debug mode only the child (the real server) may start them.
    """
    debug = os.getenv("ANIWORLD_DEBUG_MODE", "0") == "1"
    if debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return

    _wire_captcha_hooks()
    diskwatch.ensure_started()
    backup.ensure_started()
    worker.ensure_started()
    autosync.ensure_started()
    from . import watchlist

    watchlist.ensure_started()
    from . import upgrades

    upgrades.ensure_started()
    from . import release_calendar

    release_calendar.ensure_started()
    from . import completeness

    completeness.ensure_started()
    try:
        from .discord_bot import start_if_enabled

        start_if_enabled()
    except Exception as exc:
        logger.warning("Discord bot not started: %s", exc)


def _wire_captcha_hooks():
    """Let the playwright captcha module report into the queue without importing us."""
    from ..playwright import captcha
    from . import captcha_push

    # Also push to Telegram so the captcha gets solved in time
    captcha._on_captcha_start = captcha_push.on_captcha_start
    captcha._on_captcha_end = captcha_push.on_captcha_end
    captcha._web_mode = True


def _proxy_options():
    """Let waitress take the client IP from a reverse proxy we trust.

    Only connections coming from ANIWORLD_WEB_TRUSTED_PROXY may set
    X-Forwarded-For, the header is stripped from everyone else so a client
    cannot fake its address (the login throttle counts per IP).
    """
    trusted_proxy = os.getenv("ANIWORLD_WEB_TRUSTED_PROXY", "").strip()
    if not trusted_proxy:
        return {}
    return {
        "trusted_proxy": trusted_proxy,
        "trusted_proxy_count": 1,
        "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"},
        "clear_untrusted_proxy_headers": True,
    }


def start_web_ui(
    host="127.0.0.1",
    port=DEFAULT_PORT,
    open_browser=True,
    auth_enabled=False,
    sso_enabled=False,
    force_sso=False,
):
    import threading
    import webbrowser

    # Env overrides keep Docker deployments configurable without CLI flags
    force_sso = force_sso or os.getenv("ANIWORLD_WEB_FORCE_SSO", "0") == "1"
    sso_enabled = sso_enabled or force_sso or os.getenv("ANIWORLD_WEB_SSO", "0") == "1"
    auth_enabled = (
        auth_enabled or force_sso or os.getenv("ANIWORLD_WEB_AUTH", "0") == "1"
    )

    app = create_app(
        auth_enabled=auth_enabled, sso_enabled=sso_enabled, force_sso=force_sso
    )

    display_host = "localhost" if host == "127.0.0.1" else host
    url = f"http://{display_host}:{port}"
    print(f"Starting AniWorld Web UI on {url}")
    if host != "127.0.0.1" and not auth_enabled:
        logger.warning(
            "The Web UI runs without a login: whoever reaches port %s controls it. "
            "Turn the login on with --web-auth or ANIWORLD_WEB_AUTH=1.",
            port,
        )

    debug = os.getenv("ANIWORLD_DEBUG_MODE", "0") == "1"
    # The reloader re-executes this function in a child process, only the parent
    # should open the browser or it opens twice.
    if open_browser and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()

    if debug:
        # Only with --debug on the command line, never in normal runs
        app.run(host=host, port=port, debug=True)  # nosec B201
    else:
        from waitress import serve

        # waitress defaults to 4 threads: a page with dozens of posters queued behind
        # each other. ANIWORLD_WEB_THREADS overrides the default of 16.
        try:
            threads = max(1, int(os.getenv("ANIWORLD_WEB_THREADS", "") or 16))
        except ValueError:
            threads = 16
        serve(app, host=host, port=port, threads=threads, **_proxy_options())
