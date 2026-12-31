"""Shared fixtures.

Every test runs against a throwaway config directory, a throwaway database and
a throwaway download folder, so nothing here can touch a real install. None of
these tests reach the network, providers are never called for real.
"""

import os
import shutil
import socket
import tempfile
from pathlib import Path

import pytest
from curl_cffi import AsyncCurl, Curl
from patchright.async_api import BrowserType as AsyncBrowserType
from patchright.sync_api import BrowserType

# Has to happen before aniworld is imported: config.py reads this at import
# time to decide where .env, the database and the flask secret live.
_SANDBOX = Path(tempfile.mkdtemp(prefix="aniworld-tests-"))
_CONFIG = _SANDBOX / "config"
_CONFIG.mkdir()
# An absent .env triggers migration from the user's real ~/.aniworld folder.
(_CONFIG / ".env").touch()
os.environ["ANIWORLD_INSTALL_FOLDER"] = str(_CONFIG)


def blocked_network(*args, **kwargs):
    raise RuntimeError(
        "a test tried to open a network connection, stub the fetch instead"
    )


def block_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", blocked_network)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked_network)
    monkeypatch.setattr(socket.socket, "sendto", blocked_network)
    monkeypatch.setattr(socket, "create_connection", blocked_network)
    monkeypatch.setattr(socket, "getaddrinfo", blocked_network)
    monkeypatch.setattr(socket, "gethostbyname", blocked_network)
    # libcurl and Chromium open connections outside Python's socket module.
    monkeypatch.setattr(Curl, "perform", blocked_network)
    monkeypatch.setattr(AsyncCurl, "add_handle", blocked_network)
    for browser_type in (BrowserType, AsyncBrowserType):
        monkeypatch.setattr(browser_type, "launch", blocked_network)
        monkeypatch.setattr(browser_type, "launch_persistent_context", blocked_network)
        monkeypatch.setattr(browser_type, "connect", blocked_network)
        monkeypatch.setattr(browser_type, "connect_over_cdp", blocked_network)


# Also guard application imports and test collection, before fixtures run.
_NETWORK_GUARD = pytest.MonkeyPatch()
block_network(_NETWORK_GUARD)

# These scripts are manual checks against live providers, never CI tests.
collect_ignore_glob = ["test_providers_*.py"]

from aniworld_plus.web import app as web_app
from aniworld_plus.web import db

# Prefixes wiped between tests. Settings live in the environment, so without
# this a test that flips a setting would change the next one's behaviour.
_OWNED_PREFIXES = ("ANIWORLD_", "MANGAFIRE_")


def pytest_sessionfinish(session, exitstatus):
    _NETWORK_GUARD.undo()
    shutil.rmtree(_SANDBOX, ignore_errors=True)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Nothing here may talk to aniworld.to or a hoster.

    A test that forgets to stub a fetch would otherwise pass quietly against
    the live site and start failing the day that site changes.
    """
    block_network(monkeypatch)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """Reset every setting and point downloads at a temp folder."""
    for key in list(os.environ):
        if key.startswith(_OWNED_PREFIXES):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ANIWORLD_INSTALL_FOLDER", str(_CONFIG))

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setenv("ANIWORLD_DOWNLOAD_PATH", str(downloads))
    return downloads


@pytest.fixture(autouse=True)
def no_background_threads(monkeypatch):
    """No test may start the real queue worker or Auto-Sync.

    Both spawn a daemon thread that lives for the rest of the process, and
    ensure_started() only starts one per process, so a single test that calls
    it for real leaks a thread into every test after it. fresh_db repoints
    DB_PATH per test and the worker re-reads it on every poll, so that thread
    then claims rows out of later tests' databases and marks them running and
    then failed. It shows up as an unrelated test failing on the queue order,
    on a different test each run, and only when the timing lines up.
    """
    from aniworld_plus.web import (
        autosync,
        completeness,
        diskwatch,
        history,
        new_uploads,
        release_calendar,
        worker,
    )

    monkeypatch.setattr(worker, "ensure_started", lambda: None)
    monkeypatch.setattr(autosync, "ensure_started", lambda: None)
    monkeypatch.setattr(release_calendar, "ensure_started", lambda: None)
    monkeypatch.setattr(completeness, "ensure_started", lambda: None)
    # no lists of latest uploads unless a test brings its own
    monkeypatch.setattr(new_uploads, "FEEDS", {})
    monkeypatch.setattr(completeness, "_search_failures", {})
    monkeypatch.setattr(completeness, "_last_search", {})
    # an empty calendar unless a test brings its own
    monkeypatch.setattr(release_calendar, "_cache", {})
    monkeypatch.setattr(release_calendar, "_download", lambda site: {})
    # disks are measured inline, so a test sees what it just set up
    monkeypatch.setattr(diskwatch, "ensure_started", lambda: None)
    monkeypatch.setattr(diskwatch, "inline", True)
    # a probe still running would reach into the next test
    monkeypatch.setattr(history, "_schedule_probe", lambda path: None)


@pytest.fixture(autouse=True)
def fresh_autosync_anchor(monkeypatch):
    """Auto-Sync counts fixed times from when the process first saw them.

    That moment is remembered in a module global, so without this a test that
    looks at the schedule would fix the anchor for every test after it.
    """
    from aniworld_plus.web import autosync

    monkeypatch.setattr(autosync, "_anchored_at", None)


@pytest.fixture(autouse=True)
def cli_terminal(monkeypatch):
    """CLI runs behave as if started in a terminal, with default verbosity.

    pytest's stdin is never a TTY, and entry refuses interactive search and
    menus without one. Tests of that refusal patch is_interactive back.
    """
    from aniworld_plus import console_messages, entry, logger

    monkeypatch.setattr(entry, "is_interactive", lambda: True)
    console_messages.set_verbosity()
    yield
    console_messages.set_verbosity()
    logger.configure_console()
    logger.use_log_file(logger.LOG_FILE_NAME)


@pytest.fixture
def downloads(clean_env):
    """The default download root for this test."""
    return clean_env


@pytest.fixture(autouse=True)
def fresh_source_store(monkeypatch, tmp_path):
    """Remembered episode sources live in this test's folder, never in ~/.aniworld."""
    from aniworld_plus.models.common import numbering

    monkeypatch.setattr(
        numbering, "_sources", numbering._SourceStore(tmp_path / "episode-sources.db")
    )
    numbering._read_episode_url.cache_clear()


@pytest.fixture(autouse=True)
def fresh_db(clean_env, monkeypatch, tmp_path):
    """A brand new database per test."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "aniworld.db")
    monkeypatch.setattr(db, "_initialized", False)
    db.init_db()
    yield
    monkeypatch.setattr(db, "_initialized", False)


@pytest.fixture
def make_app(monkeypatch):
    """Build a real app without starting the worker or the discord bot."""

    def factory(**kwargs):
        monkeypatch.setattr(web_app, "_start_background_services", lambda: None)
        application = web_app.create_app(**kwargs)
        application.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        return application

    return factory


@pytest.fixture
def app(make_app):
    """The usual setup: no accounts, everyone is an admin."""
    return make_app()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_app(make_app):
    return make_app(auth_enabled=True)


@pytest.fixture
def auth_client(auth_app):
    return auth_app.test_client()


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------
@pytest.fixture
def queue_item():
    """Put an item in the queue with sensible defaults."""

    def factory(title="Test Anime", episodes=None, **kwargs):
        options = {
            "series_url": f"https://aniworld.to/anime/stream/{title.lower()}",
            "language": "German Dub",
            "provider": "VOE",
        }
        options.update(kwargs)
        return db.add_to_queue(
            title=title,
            episodes=episodes if episodes is not None else ["ep1"],
            **options,
        )

    return factory


@pytest.fixture
def episode_file(downloads):
    """Create a fake downloaded episode and return its path."""

    def factory(title, season, episode, base=None, suffix=".mkv", size=1024):
        root = Path(base) if base else downloads
        folder = root / title / f"Season {season}"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{title} S{season:02d}E{episode:03d}{suffix}"
        path.write_bytes(b"x" * size)
        return path

    return factory


@pytest.fixture
def api_key():
    """Mint a working API key and return (raw key, id)."""
    from aniworld_plus.web import apikeys

    def factory(scope="write", name="test key", expires_days=None):
        raw = apikeys.generate()
        key_id = db.create_api_key(
            name=name,
            key_hash=apikeys.hash_key(raw),
            prefix=raw[:10],
            scope=scope,
            expires_days=expires_days,
        )
        return raw, key_id

    return factory


@pytest.fixture(autouse=True)
def _empty_catalogue(request, monkeypatch):
    """The aniworld.to catalogue stays empty unless a test brings its own."""
    if request.module.__name__.endswith("test_catalog"):
        return
    from aniworld_plus.web import catalog

    monkeypatch.setattr(catalog, "entries", list)


@pytest.fixture(autouse=True)
def _no_retry_pause(monkeypatch):
    """Failed episodes get a second try after a pause; tests do not wait for it."""
    from aniworld_plus.web import worker

    monkeypatch.setattr(worker, "_RETRY_PAUSE", 0)


@pytest.fixture(autouse=True)
def _no_file_probes(monkeypatch):
    """The library check probes every video with ffprobe; tests opt in on purpose."""
    monkeypatch.setenv("ANIWORLD_CHECK_FILE_HEALTH", "0")


@pytest.fixture(autouse=True)
def _forget_saved_logins(monkeypatch):
    """When a saved login last worked must not leak from one test to the next."""
    from aniworld_plus.models.common import http

    monkeypatch.setattr(http, "_saved_login_ok", {})
    monkeypatch.setattr(http, "_saved_login_fallbacks", {})
