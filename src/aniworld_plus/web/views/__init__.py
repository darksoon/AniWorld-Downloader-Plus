"""Blueprint registration.

Pages live under `pages.*`, everything JSON under `api.*`. The `api.` prefix is
what the auth layer uses to decide CSRF exemption, so keep it.
"""

from flask import Blueprint

from . import (
    api_autosync,
    api_calendar,
    api_film_series,
    api_history,
    api_keys,
    api_library,
    api_media,
    api_notifications,
    api_queue,
    api_requests,
    api_settings,
    api_upgrades,
    api_watchlist,
    pages,
)

# Endpoints that need an admin account rather than just a login.
ADMIN_ENDPOINTS = {
    "api.requests_approve",
    "api.requests_decline",
    "api.library_check_one",
    "api.library_file_ignore",
    "api.library_queue_language",
    "pages.settings",
    "api.get_settings",
    "api.update_settings",
    "api.public_ip",
    "api.preview_schedule",
    "api.export_env",
    "api.path_preview",
    "api.disk_space",
    "api.get_custom_css",
    "api.update_custom_css",
    "api.get_custom_shader",
    "api.update_custom_shader",
    "api.discord_status",
    "api.send_test_webhook",
    "api.add_custom_path",
    "api.update_custom_path",
    "api.delete_custom_path",
    "api.delete_library_item",
    "api.library_check",
    "api.library_check_cancel",
    "api.library_bulk_toggle",
    "api.library_check_status",
    "api.library_check_ignore",
    "api.library_cache_clear",
    "api.library_match",
    "api.library_match_clear",
    "api.library_autosync_toggle",
    "api.library_queue_missing",
    "api.library_file_delete",
    "pages.autosync",
    "pages.watchlist",
    "pages.improve",
    "api.autosync_status",
    "api.autosync_run",
    "api.list_exclusions",
    "api.add_exclusion",
    "api.delete_exclusion",
    "api.exclusion_state",
    "api.set_exclusion_state",
    "api.autosync_preview",
    "api.autosync_series",
    "api.library_notify_toggle",
    "api.pause_update",
    "api.move_item",
    "api.clear_completed",
    "api.library_missing_overview",
    "api.library_queue_all_missing",
    "api.library_queue_all_start",
    "api.library_queue_all_status",
    "api.library_file_repair",
    "api.library_auto_repair",
    "api.list_api_keys",
    "api.create_api_key",
    "api.delete_api_key",
    "api.watchlist_list",
    "api.watchlist_state",
    "api.watchlist_add",
    "api.watchlist_delete",
    "api.watchlist_check",
    "api.film_series_check",
    "api.film_series_hide",
    "api.upgrades_list",
    "api.upgrades_check",
    "api.upgrades_swap",
    "api.upgrades_dismiss",
    "api.upgrades_watch",
    "api.upgrades_clear",
}


def register_blueprints(app):
    app.register_blueprint(pages.bp)

    api = Blueprint("api", __name__, url_prefix="/api")
    for module in (
        api_media,
        api_queue,
        api_settings,
        api_library,
        api_autosync,
        api_calendar,
        api_keys,
        api_history,
        api_notifications,
        api_watchlist,
        api_upgrades,
        api_requests,
        api_film_series,
    ):
        module.register(api)
    app.register_blueprint(api)
