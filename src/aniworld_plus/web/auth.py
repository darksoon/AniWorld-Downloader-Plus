"""Optional authentication: local accounts and OIDC single sign-on.

Only wired up when the web UI is started with --web-auth / --web-sso.
"""

import math
import os
import re
import secrets
import sqlite3
import time
from functools import wraps

from flask import (
    Blueprint,
    current_app,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ..config import ANIWORLD_CONFIG_DIR
from ..logger import get_logger
from . import apikeys, db, settings_store

logger = get_logger(__name__)

_SSO_IMPORT_ERROR = None
try:
    from authlib.integrations.flask_client import OAuth

    SSO_AVAILABLE = True
except ImportError as exc:  # authlib and its client dependencies are optional
    _SSO_IMPORT_ERROR = exc

    class OAuth:  # type: ignore[no-redef]
        def init_app(self, app):
            pass

        def register(self, *args, **kwargs):
            pass

    SSO_AVAILABLE = False

oauth = OAuth()

_SECRET_KEY_PATH = ANIWORLD_CONFIG_DIR / ".flask_secret"

USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]+$")
MIN_PASSWORD_LENGTH = 8

# How often a logged-in session re-reads its role from the database.
ROLE_REFRESH_SECONDS = 60
# When an account was last deleted or given another role: every session reads
# its own again at once instead of keeping the old rights for a minute.
_accounts_changed = 0.0

auth_bp = Blueprint("auth", __name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
def get_or_create_secret_key():
    ANIWORLD_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if _SECRET_KEY_PATH.exists():
        key = _SECRET_KEY_PATH.read_bytes()
        if len(key) >= 32:
            return key
        # Cut off by a crash while it was written: anybody could sign with it
        logger.warning("The key for the sign-ins was damaged, making a new one")
        _SECRET_KEY_PATH.unlink()
    key = secrets.token_bytes(32)
    handle = os.open(str(_SECRET_KEY_PATH), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(handle, key)
    finally:
        os.close(handle)
    return key


def oidc_config():
    issuer = os.environ.get("ANIWORLD_OIDC_ISSUER_URL", "").strip()
    client_id = os.environ.get("ANIWORLD_OIDC_CLIENT_ID", "").strip()
    client_secret = os.environ.get("ANIWORLD_OIDC_CLIENT_SECRET", "").strip()
    if not (issuer and client_id and client_secret):
        return None
    return {
        "issuer_url": issuer,
        "client_id": client_id,
        "client_secret": client_secret,
        "display_name": os.environ.get("ANIWORLD_OIDC_DISPLAY_NAME", "").strip()
        or "SSO",
        "admin_user": os.environ.get("ANIWORLD_OIDC_ADMIN_USER", "").strip() or None,
        "admin_subject": os.environ.get("ANIWORLD_OIDC_ADMIN_SUBJECT", "").strip()
        or None,
    }


def _disable_oidc(app, force_sso=False):
    app.config.update(
        OIDC_ENABLED=False,
        OIDC_DISPLAY_NAME="SSO",
        OIDC_ADMIN_USER=None,
        OIDC_ADMIN_SUBJECT=None,
        FORCE_SSO=force_sso,
    )


def init_oidc(app, force_sso=False):
    config = oidc_config()
    if config is None:
        _disable_oidc(app, force_sso)
        return

    if not SSO_AVAILABLE:
        message = (
            f"Could not import Authlib's Flask client: {_SSO_IMPORT_ERROR}. "
            "Install or reinstall aniworld-plus[sso]."
        )
        if force_sso:
            raise RuntimeError(f"SSO login is forced. {message}") from _SSO_IMPORT_ERROR
        logger.error("SSO login is unavailable. %s", message)
        _disable_oidc(app)
        return

    oauth.init_app(app)
    oauth.register(
        name="oidc",
        client_id=config["client_id"],
        client_secret=config["client_secret"],
        server_metadata_url=config["issuer_url"].rstrip("/")
        + "/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )
    app.config.update(
        OIDC_ENABLED=True,
        OIDC_DISPLAY_NAME=config["display_name"],
        OIDC_ADMIN_USER=config["admin_user"],
        OIDC_ADMIN_SUBJECT=config["admin_subject"],
        FORCE_SSO=force_sso,
    )


def _expired_note():
    """Shown after a form was sent with an expired CSRF token."""
    if request.args.get("expired") != "1":
        return None
    from .settings_store import ui_language

    if ui_language() == "de":
        return "Das Formular war abgelaufen. Bitte noch einmal absenden."
    return "The form had expired. Please send it again."


def _login_view_context(error=None):
    return {
        "error": error,
        "jellyfin_login": jellyfin_url() is not None,
        "oidc_enabled": current_app.config.get("OIDC_ENABLED", False),
        "oidc_display_name": current_app.config.get("OIDC_DISPLAY_NAME", "SSO"),
        "force_sso": current_app.config.get("FORCE_SSO", False),
    }


# ---------------------------------------------------------------------------
# Session helpers
# ---------------------------------------------------------------------------
def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return {
        "id": user_id,
        "username": session.get("user_name", ""),
        "role": session.get("user_role", "user"),
    }


def current_username():
    """The signed-in user's name, or None when auth is off or nobody is."""
    if not current_app.config.get("AUTH_ENABLED", False):
        return None
    user = get_current_user()
    return user["username"] if user else None


def _sign_in(user):
    session.permanent = True
    session["user_id"] = user["id"]
    session["user_name"] = user["username"]
    session["user_role"] = user["role"]
    session["_role_checked"] = session["_since"] = time.time()


def _accounts_were_changed():
    global _accounts_changed
    _accounts_changed = time.time()


def refresh_session_role():
    """Pick up role changes (and deleted accounts) without a re-login."""
    user_id = session.get("user_id")
    if user_id is None:
        return None
    checked = session.get("_role_checked", 0)
    if checked > _accounts_changed and time.time() - checked < ROLE_REFRESH_SECONDS:
        return None

    user = db.get_user(user_id)
    if not user or (user["password_changed_at"] or 0) > session.get("_since", 0):
        session.clear()
        return redirect(url_for("auth.login"))
    session["user_role"] = user["role"]
    session["_role_checked"] = time.time()
    return None


def _wants_json():
    return request.is_json or request.path.startswith("/api/")


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if apikeys.current() is None and session.get("user_id") is None:
            if _wants_json():
                return jsonify({"error": "authentication required"}), 401
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        # The key gate already matched the scope against this endpoint
        if apikeys.current() is not None:
            return view(*args, **kwargs)
        if session.get("user_id") is None:
            if _wants_json():
                return jsonify({"error": "authentication required"}), 401
            return redirect(url_for("auth.login"))
        if session.get("user_role") != "admin":
            if _wants_json():
                return jsonify({"error": "admin access required"}), 403
            return redirect(url_for("pages.index"))
        return view(*args, **kwargs)

    return wrapper


def _validate_account(username, password):
    if not username:
        return "Username is required."
    if len(username) > 64:
        return "Username must be at most 64 characters."
    if not USERNAME_RE.match(username):
        return (
            "Username may only contain letters, digits, dots, hyphens and underscores."
        )
    return _validate_password(password)


def _validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    return None


# ---------------------------------------------------------------------------
# Local login
# ---------------------------------------------------------------------------
@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    force_sso = current_app.config.get("FORCE_SSO", False)
    if not force_sso and not db.has_any_admin():
        return redirect(url_for("auth.setup"))

    error = None
    if request.method == "POST" and not force_sso:
        throttle = current_app.extensions["login_throttle"]
        username = (request.form.get("username") or "").strip()
        ip = request.remote_addr

        wait = throttle.attempt(ip, username)
        if wait:
            minutes = max(1, math.ceil(wait / 60))
            error = f"Too many failed attempts. Try again in {minutes} minute(s)."
            response = make_response(
                render_template("login.html", **_login_view_context(error)), 429
            )
            response.headers["Retry-After"] = str(math.ceil(wait))
            return response

        password = request.form.get("password") or ""
        user = db.verify_user(username, password)
        if not user and not db.local_user_exists(username):
            # a mistyped password of a local account never goes to Jellyfin
            user = _jellyfin_user(username, password)
        if user:
            throttle.record_success(username, ip)
            _sign_in(user)
            return redirect(url_for("pages.index"))

        logger.warning("Failed login: user=%r ip=%s", username, ip)
        if throttle.retry_after(ip, username):
            logger.warning("Login locked out: user=%r ip=%s", username, ip)
        error = "Invalid username or password."

    return render_template(
        "login.html", **_login_view_context(error or _expired_note())
    )


def jellyfin_url():
    """Jellyfin server whose accounts may sign in here, or None."""
    url = os.getenv("ANIWORLD_JELLYFIN_URL", "").strip().rstrip("/")
    return url if url.startswith(("http://", "https://")) else None


def _jellyfin_user(username, password):
    """Sign in with a Jellyfin account (the Jellyseerr way).

    The account is created here on its first login; a Jellyfin administrator
    becomes an admin. The Jellyfin session made for the check is ended again.
    """
    url = jellyfin_url()
    if not url or not username or not password:
        return None
    import json as _json
    import urllib.error
    import urllib.request

    client = (
        'MediaBrowser Client="AniWorld-Downloader Plus", Device="Web",'
        ' DeviceId="aniworld-plus-login", Version="1"'
    )
    body = _json.dumps({"Username": username, "Pw": password}).encode()
    req = urllib.request.Request(
        f"{url}/Users/AuthenticateByName",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": client},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310 - admin-set URL
            data = _json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code not in (401, 403):
            logger.warning("Jellyfin login: HTTP %s", exc.code)
        return None
    except (OSError, ValueError) as exc:
        logger.warning("Jellyfin login: server not reachable: %s", exc)
        return None
    if not isinstance(data, dict) or not isinstance(data.get("User"), dict):
        return None
    account = data["User"]
    token = data.get("AccessToken")
    if token:
        try:
            urllib.request.urlopen(  # nosec B310 - admin-set URL
                urllib.request.Request(
                    f"{url}/Sessions/Logout",
                    method="POST",
                    headers={"Authorization": f'{client}, Token="{token}"'},
                ),
                timeout=5,
            ).close()
        except (OSError, ValueError):
            pass
    jf_id, name = account.get("Id"), account.get("Name") or username
    if not jf_id:
        return None
    policy = account.get("Policy") if isinstance(account.get("Policy"), dict) else {}
    if policy.get("IsDisabled"):
        return None
    # Jellyfin decides who is an admin here, in both directions, unless
    # ANIWORLD_JELLYFIN_ADMINS=0 (then every Jellyfin account is a user).
    trust = os.getenv("ANIWORLD_JELLYFIN_ADMINS", "1") != "0"
    is_admin = trust and bool(policy.get("IsAdministrator"))
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(name))[:64] or "jellyfin"
    user = db.find_or_create_sso_user(
        str(jf_id),
        f"jellyfin:{data.get('ServerId') or url}",
        safe,
        admin_subject=str(jf_id) if is_admin else None,
    )
    if user["role"] == "admin" and not is_admin and db.count_admins() > 1:
        db.update_user_role(user["id"], "user")
        user["role"] = "user"
    return user


@auth_bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@auth_bp.route("/setup", methods=["GET", "POST"])
def setup():
    if current_app.config.get("FORCE_SSO", False) or db.has_any_admin():
        return redirect(url_for("auth.login"))

    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        error = _validate_account(username, password)
        if not error and password != (request.form.get("confirm") or ""):
            error = "Passwords do not match."
        if not error:
            user_id = db.create_user(username, password, role="admin")
            _sign_in({"id": user_id, "username": username, "role": "admin"})
            return redirect(url_for("pages.index"))

    return render_template("setup.html", error=error or _expired_note())


# ---------------------------------------------------------------------------
# OIDC
# ---------------------------------------------------------------------------
@auth_bp.route("/oidc/login")
def oidc_login():
    if not current_app.config.get("OIDC_ENABLED", False):
        return redirect(url_for("auth.login"))
    try:
        nonce = secrets.token_urlsafe(32)
        session["oidc_nonce"] = nonce
        return oauth.oidc.authorize_redirect(
            url_for("auth.oidc_callback", _external=True), nonce=nonce
        )
    except Exception:
        logger.exception("SSO provider unavailable")
        return render_template(
            "login.html",
            **_login_view_context("SSO provider is currently unavailable."),
        )


@auth_bp.route("/oidc/callback")
def oidc_callback():
    if not current_app.config.get("OIDC_ENABLED", False):
        return redirect(url_for("auth.login"))

    try:
        token = oauth.oidc.authorize_access_token()
        nonce = session.pop("oidc_nonce", None)
        userinfo = token.get("userinfo") or oauth.oidc.parse_id_token(
            token, nonce=nonce
        )

        subject = userinfo.get("sub", "")
        raw_name = (
            userinfo.get("preferred_username") or userinfo.get("email") or subject
        )
        username = re.sub(r"[^a-zA-Z0-9._-]", "_", raw_name)
        issuer = userinfo.get("iss") or (oidc_config() or {}).get("issuer_url", "")

        user = db.find_or_create_sso_user(
            subject=subject,
            issuer=issuer,
            username=username,
            # Compared before the clean-up, which makes "a b" and "a_b" the same
            admin_user=current_app.config.get("OIDC_ADMIN_USER"),
            provider_name=raw_name,
            admin_subject=current_app.config.get("OIDC_ADMIN_SUBJECT"),
        )
        logger.info("SSO login: user=%s issuer=%s", username, issuer)
        _sign_in(user)
        return redirect(url_for("pages.index"))
    except Exception:
        logger.exception("SSO login failed")
        return render_template(
            "login.html",
            **_login_view_context("SSO login failed. Please try again."),
        )


# ---------------------------------------------------------------------------
# User management API (rendered on the settings page)
# ---------------------------------------------------------------------------
@auth_bp.route("/admin/api/users")
@admin_required
def admin_list_users():
    return jsonify({"users": db.list_users()})


@auth_bp.route("/admin/api/users", methods=["POST"])
@admin_required
def admin_create_user():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    role = data.get("role", "user")

    error = _validate_account(username, password)
    if error:
        return jsonify({"error": error}), 400
    if role not in ("admin", "user"):
        return jsonify({"error": "Invalid role"}), 400

    try:
        user_id = db.create_user(username, password, role)
    except sqlite3.IntegrityError:
        return jsonify({"error": "That username is already taken"}), 409
    return jsonify({"id": user_id, "username": username, "role": role})


@auth_bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    """The signed-in user's own page: a new password for local accounts."""
    user = db.get_user(session.get("user_id"))
    if not user:
        return redirect(url_for("auth.login"))
    error = None
    if request.method == "POST" and user["auth_method"] == "local":
        error = _change_password(user)
        if not error:
            return redirect(url_for("auth.account", changed=1))
    return render_template(
        "account.html",
        account=user,
        error=error,
        changed=request.args.get("changed") == "1" and not error,
        saved=request.args.get("saved") == "1" and not error,
        min_length=MIN_PASSWORD_LENGTH,
        own=db.get_own_defaults(user["id"]),
        languages=_languages(),
        paths=db.get_custom_paths(),
    )


def _languages():
    from ..config import LANG_LABELS

    skipped = settings_store.english_sub_disabled()
    return [
        label
        for label in dict.fromkeys(LANG_LABELS.values())
        if not (skipped and label == "English Sub")
    ]


@auth_bp.route("/account/defaults", methods=["POST"])
def account_defaults():
    """What the signed-in user's download dialog starts with."""
    user = db.get_user(session.get("user_id"))
    if not user:
        return redirect(url_for("auth.login"))
    language = request.form.get("language") or None
    if language not in _languages():
        language = None
    known = {str(path["id"]): path["id"] for path in db.get_custom_paths()}
    path_id = known.get(request.form.get("path") or "")
    db.set_own_defaults(user["id"], language, path_id)
    return redirect(url_for("auth.account", saved=1))


def _change_password(user):
    """Check the form and save the new password. Returns an error text or None."""
    fresh = request.form.get("password") or ""
    ip = request.remote_addr
    throttle = current_app.extensions["login_throttle"]
    error = _validate_password(fresh)
    if error:
        return error
    if fresh != (request.form.get("confirm") or ""):
        return "Passwords do not match."
    # Somebody at an open browser must not guess the old one either
    if throttle.attempt(ip, user["username"]):
        return "Too many failed attempts. Try again later."
    if not db.verify_user(user["username"], request.form.get("current") or ""):
        return "The current password is wrong."
    throttle.record_success(user["username"], ip)
    db.set_password(user["id"], fresh)
    session["_since"] = time.time()  # this sign-in stays, all others end
    logger.info("Password changed: user=%s", user["username"])
    return None


@auth_bp.route("/admin/api/users/<int:user_id>/password", methods=["PUT"])
@admin_required
def admin_set_password(user_id):
    data = request.get_json(silent=True)
    password = data.get("password") if isinstance(data, dict) else None
    if not isinstance(password, str):
        return jsonify({"error": "password is required"}), 400
    error = _validate_password(password)
    if error:
        return jsonify({"error": error}), 400
    if not db.set_password(user_id, password):
        return jsonify({"error": "Only local accounts have a password here"}), 404
    if user_id == session.get("user_id"):
        session["_since"] = time.time()
    _accounts_were_changed()
    logger.info("Password reset by an admin: user id=%s", user_id)
    return jsonify({"ok": True})


@auth_bp.route("/admin/api/users/<int:user_id>", methods=["DELETE"])
@admin_required
def admin_delete_user(user_id):
    if user_id == session.get("user_id"):
        return jsonify({"error": "Cannot delete your own account"}), 400
    ok, error = db.delete_user(user_id)
    _accounts_were_changed()
    return (jsonify({"ok": True}), 200) if ok else (jsonify({"error": error}), 400)


@auth_bp.route("/admin/api/users/<int:user_id>/auto-approve", methods=["PUT"])
@admin_required
def admin_update_auto_approve(user_id):
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
        return jsonify({"error": "enabled must be true or false"}), 400
    if not db.set_auto_approve(user_id, data["enabled"]):
        return jsonify({"error": "User not found"}), 404
    return jsonify({"ok": True})


@auth_bp.route("/admin/api/users/<int:user_id>/role", methods=["PUT"])
@admin_required
def admin_update_role(user_id):
    data = request.get_json(silent=True) or {}
    ok, error = db.update_user_role(user_id, data.get("role", ""))
    _accounts_were_changed()
    return (jsonify({"ok": True}), 200) if ok else (jsonify({"error": error}), 400)
