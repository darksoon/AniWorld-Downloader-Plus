"""CLI hardening: secrets, the API client, .env writes and terminal output."""

import _socket
import json
import re
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
from dotenv import dotenv_values

from aniworld_plus import arguments
from aniworld_plus.cli import client as client_module
from aniworld_plus.cli.client import (
    ApiError,
    Client,
    InvalidServer,
    ServerUnreachable,
    parse_server,
    resolve_connection,
)
from aniworld_plus.env import ENV_TEMPLATE_PATH
from aniworld_plus.secrets_policy import is_secret

SECRET_WORDS = ("TOKEN", "SECRET", "PASS", "KEY")


def _secret_template_keys():
    keys = dotenv_values(ENV_TEMPLATE_PATH, interpolate=False)
    return [k for k in keys if any(word in k for word in SECRET_WORDS)]


def test_template_has_secret_keys_to_check():
    assert "ANIWORLD_API_KEY" in _secret_template_keys()


def test_every_secret_template_key_is_masked_in_the_debug_dump(monkeypatch, capsys):
    keys = _secret_template_keys()
    for index, key in enumerate(keys):
        monkeypatch.setenv(key, f"leak-{index}-value")
    arguments._print_startup_environment()
    err = capsys.readouterr().err
    assert "leak-" not in err
    for key in keys:
        assert is_secret(key)
        assert re.search(rf"^{key}=XXXXXXXX$", err, re.MULTILINE)


def test_is_secret_is_shared_with_config_command():
    from aniworld_plus.cli.commands import config

    assert config.is_secret is is_secret
    assert is_secret("anIWorld_api_key")
    assert is_secret("ANIWORLD_WEBHOOK_URL")
    assert not is_secret("ANIWORLD_LANGUAGE")


@pytest.mark.parametrize("key", ["ANIWORLD_LANGUAGE", "ANIWORLD_PROVIDER"])
def test_plain_settings_stay_readable(monkeypatch, capsys, key):
    monkeypatch.setenv(key, "visible")
    arguments._print_startup_environment()
    assert f"{key}='visible'" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# The API client against real local HTTP servers
# ---------------------------------------------------------------------------
def _loopback_connection(address, timeout=None, source_address=None, **kwargs):
    host, port = address[0], address[1]
    if host not in ("127.0.0.1", "localhost"):
        raise RuntimeError("a test tried to open a network connection")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if timeout is not None:
        sock.settimeout(timeout)
    _socket.socket.connect(sock, ("127.0.0.1", port))
    return sock


@pytest.fixture
def loopback(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _loopback_connection)


class _Recorder(BaseHTTPRequestHandler):
    routes: ClassVar[dict] = {}
    seen: ClassVar[list] = []

    def _handle(self):
        type(self).seen.append(
            (self.command, self.path, {k.lower(): v for k, v in self.headers.items()})
        )
        answer = type(self).routes.get(self.path)
        if answer is None:
            # A proxy gets the absolute URL as the path
            answer = (200, {"ok": True, "via": "proxy"}, {})
        status, body, headers = answer
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _handle

    def log_message(self, *args):
        pass


@pytest.fixture
def make_server(loopback):
    servers = []

    def factory(routes):
        handler = type("Handler", (_Recorder,), {"routes": routes, "seen": []})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server, handler

    yield factory
    for server in servers:
        server.shutdown()
        server.server_close()


def _url(server):
    return f"http://127.0.0.1:{server.server_address[1]}"


def test_cross_origin_redirect_is_refused_and_key_stays(make_server):
    other, other_handler = make_server({"/api/ping": (200, {"ok": True}, {})})
    target = f"http://localhost:{other.server_address[1]}/api/ping"
    main, main_handler = make_server({"/api/ping": (302, b"", {"Location": target})})
    client = Client(_url(main), "secret-key")
    with pytest.raises(ApiError) as caught:
        client.get("ping")
    assert "not followed" in caught.value.message
    assert other_handler.seen == []
    assert main_handler.seen[0][2].get("x-api-key") == "secret-key"


def test_same_origin_redirect_is_followed(make_server):
    server, handler = make_server(
        {
            "/api/ping": (302, b"", {"Location": "/api/pong"}),
            "/api/pong": (200, {"pong": True}, {}),
        }
    )
    assert Client(_url(server), "k").get("ping") == {"pong": True}
    assert [path for _, path, _ in handler.seen] == ["/api/ping", "/api/pong"]


def test_local_calls_never_go_through_a_proxy(make_server, monkeypatch):
    proxy, proxy_handler = make_server({})
    server, _ = make_server({"/api/ping": (200, {"direct": True}, {})})
    for name in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY"):
        monkeypatch.setenv(name, _url(proxy))
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    assert Client(_url(server), "secret").get("ping") == {"direct": True}
    assert proxy_handler.seen == []


def test_garbage_answer_is_unreachable_not_a_traceback(loopback):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def answer():
        conn, _ = listener.accept()
        conn.recv(4096)
        conn.sendall(b"SSH-2.0-OpenSSH_9.6\r\n")
        conn.close()

    threading.Thread(target=answer, daemon=True).start()
    try:
        with pytest.raises(ServerUnreachable):
            Client(f"http://127.0.0.1:{listener.getsockname()[1]}").get("ping")
    finally:
        listener.close()


@pytest.mark.parametrize("payload", [b"[1, 2]", b'"text"', b"42"])
def test_non_object_json_is_an_api_error(payload):
    client = Client("http://test", transport=lambda *a: (200, payload))
    with pytest.raises(ApiError):
        client.get("ping")


def test_transport_value_errors_are_unreachable(monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("bad thing")

    monkeypatch.setattr(client_module, "build_opener_for", broken)
    with pytest.raises(ServerUnreachable):
        client_module.urllib_transport("GET", "http://127.0.0.1:1/x", {}, None, 1)


@pytest.mark.parametrize(
    "value, fragment",
    [
        ("ftp://host", "http:// or https://"),
        ("http://host:abc", "port"),
        ("http://host:99999", "port"),
        ("http://", "host"),
        ("https://", "host"),
        ("http://host/?x=1", "query"),
    ],
)
def test_bad_server_values_are_rejected(value, fragment):
    with pytest.raises(InvalidServer) as caught:
        parse_server(value)
    assert fragment in str(caught.value)


def test_server_credentials_become_basic_auth_and_are_never_shown():
    base, credentials = parse_server("http://user:pw@host:8080/sub/")
    assert base == "http://host:8080/sub"
    assert credentials == "user:pw"
    seen = {}

    def transport(method, url, headers, body, timeout):
        seen.update(url=url, headers=headers)
        return 200, b"{}"

    Client("http://user:pw@host:8080", transport=transport).get("ping")
    assert "user" not in seen["url"]
    assert seen["headers"]["Authorization"].startswith("Basic ")


def test_bad_server_flag_is_exit_2_with_one_line(capsys):
    from aniworld_plus.cli import commands

    code = commands.run(["--server", "http://user:pw@host:abc", "queue", "status"])
    err = capsys.readouterr().err
    assert code == 2
    assert "--server" in err and "port" in err
    assert "pw" not in err and "Traceback" not in err


def test_unexpected_errors_are_one_line(monkeypatch, capsys):
    from aniworld_plus.cli import commands
    from aniworld_plus.cli.commands import queue

    def boom(ctx):
        raise RuntimeError("kaputt\nsecond line")

    monkeypatch.setattr(queue, "cmd_status", boom)
    code = commands.run(["--server", "http://test", "queue", "status"])
    err = capsys.readouterr().err
    assert code == 1
    assert "RuntimeError: kaputt" in err and "second line" not in err
    assert "Traceback" not in err
    monkeypatch.setenv("ANIWORLD_DEBUG_MODE", "1")
    with pytest.raises(RuntimeError):
        commands.run(["--server", "http://test", "queue", "status"])


def test_server_and_key_precedence(monkeypatch, tmp_path):
    from aniworld_plus import env

    env_file = tmp_path / ".env"
    env_file.write_text(
        "ANIWORLD_SERVER=http://from-dotenv:1\nANIWORLD_API_KEY=dotenv-key\n"
    )
    monkeypatch.setattr(env, "resolve_app_dir", lambda default_dir=None: tmp_path)
    found = resolve_connection()
    assert found["server"] == "http://from-dotenv:1"
    assert found["server_source"] == ".env"
    assert found["api_key"] == "dotenv-key" and found["api_key_source"] == ".env"
    monkeypatch.setenv("ANIWORLD_SERVER", "http://from-env:2")
    monkeypatch.setenv("ANIWORLD_API_KEY", "env-key")
    found = resolve_connection()
    assert (found["server"], found["server_source"]) == (
        "http://from-env:2",
        "environment",
    )
    assert (found["api_key"], found["api_key_source"]) == ("env-key", "environment")
    found = resolve_connection("http://flag:3", "flag-key")
    assert (found["server_source"], found["api_key_source"]) == ("flag", "flag")
    env_file.write_text("")
    monkeypatch.delenv("ANIWORLD_SERVER")
    monkeypatch.delenv("ANIWORLD_API_KEY")
    found = resolve_connection()
    assert found["server_source"] == "default" and found["api_key"] is None


# ---------------------------------------------------------------------------
# .env writes
# ---------------------------------------------------------------------------
LINE_BREAKS = [
    "\n",
    "\r",
    "\x00",
    "\x0b",
    "\x0c",
    "\x1c",
    "\x1d",
    "\x1e",
    "\x85",
    " ",
    " ",
]


@pytest.mark.parametrize("char", LINE_BREAKS)
def test_persist_refuses_values_that_could_add_a_line(tmp_path, char):
    from aniworld_plus.env import EnvValueError, persist_env_values

    env_file = tmp_path / ".env"
    env_file.write_text("ANIWORLD_LANGUAGE=German Dub\n")
    with pytest.raises(EnvValueError):
        persist_env_values(env_file, {"ANIWORLD_LANGUAGE": f"x{char}ANIWORLD_EVIL=1"})
    assert env_file.read_text() == "ANIWORLD_LANGUAGE=German Dub\n"


@pytest.mark.parametrize("key", ["BAD KEY", "Ä_KEY", "1KEY", "KEY=1", ""])
def test_persist_refuses_bad_keys(tmp_path, key):
    from aniworld_plus.env import EnvValueError, persist_env_values

    with pytest.raises(EnvValueError):
        persist_env_values(tmp_path / ".env", {key: "1"})


def test_rewrite_keeps_a_value_with_a_unicode_separator_on_its_line(tmp_path):
    from aniworld_plus.env import persist_env_values

    env_file = tmp_path / ".env"
    env_file.write_bytes("ANIWORLD_A='one ANIWORLD_EVIL=1'\r\nANIWORLD_B=2\n".encode())
    persist_env_values(env_file, {"ANIWORLD_B": "3"})
    lines = env_file.read_bytes().decode("utf-8").split("\n")
    assert lines == ["ANIWORLD_A='one ANIWORLD_EVIL=1'", "ANIWORLD_B=3", ""]
    assert "ANIWORLD_EVIL" not in dotenv_values(env_file)


def test_merge_does_not_split_on_unicode_separators(tmp_path):
    from aniworld_plus.env import _merged_env_text

    merged = _merged_env_text(
        "ANIWORLD_A=\nANIWORLD_B=\n", "ANIWORLD_A=x ANIWORLD_B=evil\n"
    )
    assert "ANIWORLD_B=\n" in merged
    assert "\nANIWORLD_B=evil" not in merged


@pytest.mark.parametrize("char", [" ", "\x85", "\x00", "\n"])
def test_config_set_refuses_line_breaks(char, capsys):
    from aniworld_plus.cli import commands

    code = commands.run(["config", "set", "language", f"German Dub{char}X=1"])
    assert code == 2
    assert "one line" in capsys.readouterr().err


@pytest.mark.parametrize("char", [" ", "\x1e"])
def test_settings_api_refuses_line_breaks(char):
    from aniworld_plus.web.settings_store import SettingsError, update_settings

    with pytest.raises(SettingsError):
        update_settings({"download_path": f"/tmp/x{char}ANIWORLD_EVIL=1"})


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_unchanged_env_is_still_made_private(tmp_path):
    from aniworld_plus.env import persist_env_values

    env_file = tmp_path / ".env"
    env_file.write_text("ANIWORLD_LANGUAGE=x\n")
    env_file.chmod(0o644)
    assert persist_env_values(env_file, {"ANIWORLD_LANGUAGE": "x"}) is False
    assert env_file.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_new_database_is_private(tmp_path, monkeypatch):
    from aniworld_plus.web import db

    path = tmp_path / "new.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.get_db().close()
    assert path.stat().st_mode & 0o777 == 0o600


# ---------------------------------------------------------------------------
# Terminal output
# ---------------------------------------------------------------------------
def _output(**kwargs):
    import io

    from aniworld_plus.cli.ui import Output

    kwargs.setdefault("file", io.StringIO())
    kwargs.setdefault("err_file", io.StringIO())
    kwargs.setdefault("width", 100)
    return Output(**kwargs)


def test_clean_strips_control_characters_but_keeps_tab_and_newline():
    from aniworld_plus.cli.ui import clean

    assert clean("a\x1b]0;pwned\x07b\x9bc\rd\x7fe\tf\ng") == "a]0;pwnedbcde\tf\ng"


def test_server_text_cannot_reach_the_terminal_raw():
    out = _output(force_terminal=True)
    evil = "Title\x1b[2J\x1b]0;x\x07"
    table = out.table("A", "B")
    table.add_row(evil, out.text(evil, (evil, "title")))
    out.print(table)
    out.print(out.kv([("k", evil)]))
    out.error(evil, evil)
    out.warn(evil)
    text = out.file.getvalue() + out.err_file.getvalue()
    assert "\x1b[2J" not in text and "\x1b]0;" not in text and "\x07" not in text


def test_explicit_plain_is_ascii_only():
    out = _output(plain=True)
    out.print(out.text("a", out.sep(), "b … 3× → done"))
    out.error("failed")
    text = out.file.getvalue() + out.err_file.getvalue()
    assert text.isascii()
    assert "a - b ... 3x -> done" in text


def test_non_utf8_stream_gets_the_ascii_mask(tmp_path, monkeypatch):
    import io

    from aniworld_plus.cli import commands
    from aniworld_plus.cli.commands import config as cfg
    from aniworld_plus.cli.ui import Output

    env = tmp_path / ".env"
    env.write_text("ANIWORLD_WEB_ADMIN_PASS=hunter2\n")
    monkeypatch.setattr(cfg, "_paths", lambda: (tmp_path, env))
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="latin-1", errors="replace")
    out = Output(file=stream, err_file=io.StringIO(), width=100)
    assert commands.run(["config", "show"], output=out) == 0
    stream.flush()
    assert cfg.ASCII_MASK.encode() in raw.getvalue()
    assert b"hunter2" not in raw.getvalue()


def test_config_get_secret_on_a_terminal_shows_the_mask(tmp_path, monkeypatch):
    import io

    from aniworld_plus.cli import commands
    from aniworld_plus.cli.commands import config as cfg

    class Tty(io.StringIO):
        def isatty(self):
            return True

    env = tmp_path / ".env"
    env.write_text("ANIWORLD_WEB_ADMIN_PASS=hunter2\n")
    monkeypatch.setattr(cfg, "_paths", lambda: (tmp_path, env))
    out = _output(file=Tty())
    assert commands.run(["config", "get", "web_admin_pass"], output=out) == 0
    assert out.file.getvalue().strip() == cfg.MASK


# ---------------------------------------------------------------------------
# Polling, paging, narrow terminals
# ---------------------------------------------------------------------------
def _run(argv, transport, *, width=120, json_mode=False):
    from aniworld_plus.cli import commands

    out = _output(width=width, json_mode=json_mode, force_terminal=False)
    code = commands.run(
        argv,
        output=out,
        client_factory=lambda args: Client("http://test", transport=transport),
    )
    return code, out.file.getvalue(), out.err_file.getvalue()


def test_poller_retries_then_gives_up():
    from aniworld_plus.cli.commands import Poller

    out = _output()
    sleeps = []
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ServerUnreachable("http://x", "connection refused")
        return "ok"

    poller = Poller(out, attempts=3, sleep=sleeps.append)
    assert poller.call(flaky) == "ok"
    assert sleeps == [1.0, 2.0]
    assert "retrying" in out.err_file.getvalue()

    def dead():
        raise ServerUnreachable("http://x", "connection refused")

    with pytest.raises(ServerUnreachable):
        Poller(out, attempts=2, sleep=sleeps.append).call(dead)


def test_library_wait_survives_a_short_outage(monkeypatch):
    answers = iter(
        [
            ServerUnreachable("http://test", "connection refused"),
            {"running": True, "progress": {"done": 1, "total": 2}},
            ServerUnreachable("http://test", "connection refused"),
            {"running": False, "report": {"checked": 1, "complete": 1}},
        ]
    )

    def transport(method, url, headers, body, timeout):
        if method == "POST":
            return 200, b'{"ok": true}'
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return 200, json.dumps(answer).encode()

    import time as time_module

    monkeypatch.setattr(time_module, "sleep", lambda s: None)
    code, _, err = _run(["library", "check", "--wait"], transport)
    assert code == 0
    assert err.count("Connection lost") == 2


def test_narrowed_status_filters_read_every_page():
    from urllib.parse import parse_qs, urlsplit

    rows = [
        {"id": i, "title": f"T{i}", "status": "queued", "parked": i % 2}
        for i in range(450)
    ]
    seen = []

    def transport(method, url, headers, body, timeout):
        params = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        seen.append(params)
        offset = int(params.get("offset", 0))
        limit = int(params["limit"])
        page = rows[offset : offset + limit]
        return 200, json.dumps({"items": page, "total": len(rows)}).encode()

    code, out, _ = _run(["queue", "--status", "parked", "--json"], transport)
    data = json.loads(out)
    assert code == 0
    assert [p.get("offset", "0") for p in seen] == ["0", "200", "400"]
    assert all(p["status"] == "failed" for p in seen)
    assert data["matched"] == 225 and data["total"] == 450


def test_attention_and_waiting_use_the_server_filter():
    calls = []

    def transport(method, url, headers, body, timeout):
        calls.append(url)
        return 200, b'{"items": [], "total": 0}'

    _run(["queue", "--status", "attention", "--json"], transport)
    _run(["queue", "--status", "waiting", "--json"], transport)
    assert "status=failed" in calls[0] and "status=queued" in calls[1]


@pytest.mark.parametrize("width", [40, 60])
def test_narrow_terminal_keeps_id_and_title(width):
    rows = [
        {
            "id": 12345,
            "title": "Frieren Beyond Journeys End",
            "status": "queued",
            "language": "German Dub",
            "provider": "Vidmoly",
            "total_episodes": 28,
        }
    ]

    def transport(*args):
        return 200, json.dumps({"items": rows, "total": 1}).encode()

    _, out, _ = _run(["queue"], transport, width=width)
    assert "#12345" in out and "Frieren" in out


# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "latest, code",
    [("v5.8.4", 0), ("v99.0.0", 1), (OSError("offline"), 3)],
)
def test_both_update_checks_share_their_exit_codes(monkeypatch, capsys, latest, code):
    from aniworld_plus import appinfo, entry

    def fetch(timeout=5):
        if isinstance(latest, Exception):
            raise latest
        return appinfo.public_version(latest), appinfo.RELEASES_PAGE

    monkeypatch.setattr(appinfo, "VERSION", "5.8.4")
    monkeypatch.setattr(appinfo, "get_version", lambda: "5.8.4")
    monkeypatch.setattr(appinfo, "fetch_latest_release", fetch)
    assert entry.aniworld(["--check-update"]) == code
    for extra in ([], ["--json"]):
        assert _run(["version", "--check", *extra], None)[0] == code


@pytest.mark.parametrize(
    "path, argv, payload",
    [
        (
            "/api/autosync/status",
            ["autosync", "status"],
            {"enabled": True, "last_report": {"error": "boom"}},
        ),
        (
            "/api/autosync/preview",
            ["autosync", "preview"],
            {"results": [{"title": "x", "status": "error"}]},
        ),
    ],
)
def test_autosync_exit_code_is_the_same_with_json(path, argv, payload):
    def transport(*args):
        return 200, json.dumps(payload).encode()

    plain = _run(argv, transport)[0]
    machine = _run([*argv, "--json"], transport)[0]
    assert plain == machine == 1


def test_declined_confirmation_is_exit_2_and_json(monkeypatch):
    from aniworld_plus.cli.commands import Context

    monkeypatch.setattr(Context, "confirm", lambda self, question: False)

    def transport(*args):
        raise AssertionError("nothing may be sent")

    code, out, _ = _run(["queue", "rm", "3", "--json"], transport)
    assert code == 2
    assert json.loads(out) == {
        "ok": False,
        "declined": True,
        "error": "Nothing removed.",
    }
    code, _, err = _run(["queue", "cancel", "3"], transport)
    assert code == 2 and "Nothing cancelled." in err


# ---------------------------------------------------------------------------
# Read-only commands leave the config folder alone
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["config", "path"],
        ["config", "show"],
        ["config", "get", "language"],
        ["doctor", "--offline", "--server", "http://127.0.0.1:9"],
        ["search", "x", "--site", "not-a-site"],
    ],
)
def test_read_only_commands_create_no_env(tmp_path, argv):
    import os
    import subprocess
    import sys

    home = tmp_path / "home"
    home.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ANIWORLD_", "HTTP", "http", "NO_PROXY", "no_proxy"))
    }
    env["HOME"] = str(home)
    env["ANIWORLD_INSTALL_FOLDER"] = str(home / ".aniworld")
    result = subprocess.run(
        [sys.executable, "-m", "aniworld_plus", *argv],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode in (0, 1, 2, 3), result.stderr
    assert "Traceback" not in result.stderr
    folder = home / ".aniworld"
    assert not (folder / ".env").exists()
    assert not (folder / ".env.lock").exists()


def test_config_set_still_creates_the_env(tmp_path):
    import os
    import subprocess
    import sys

    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANIWORLD_")}
    env["HOME"] = str(home)
    env["ANIWORLD_INSTALL_FOLDER"] = str(home / ".aniworld")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "aniworld_plus",
            "config",
            "set",
            "language",
            "German Sub",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    text = (home / ".aniworld" / ".env").read_text()
    assert "ANIWORLD_LANGUAGE='German Sub'" in text


# ---------------------------------------------------------------------------
# Argument checks and smaller fixes
# ---------------------------------------------------------------------------
def _no_server(*args):
    raise AssertionError("nothing may be sent")


def test_queue_add_refuses_an_unknown_provider(capsys):
    code, _, err = _run(
        ["queue", "add", "https://aniworld.to/anime/stream/x", "-p", "Nope"],
        _no_server,
    )
    assert code == 2 and "unknown provider" in err


def test_queue_add_refuses_title_for_several_series():
    code, _, err = _run(
        [
            "queue",
            "add",
            "https://aniworld.to/anime/stream/a",
            "https://aniworld.to/anime/stream/b/staffel-1",
            "--title",
            "Mine",
        ],
        _no_server,
    )
    assert code == 2 and "--title" in err


def _add_transport(posted):
    def transport(method, url, headers, body, timeout):
        if method == "POST":
            posted.append(json.loads(body))
            return 200, b'{"queued": 1, "queue_id": 9}'
        return 200, b'{"title": "X"}'

    return transport


def test_queue_add_takes_language_and_provider_from_the_env(monkeypatch):
    monkeypatch.setenv("ANIWORLD_LANGUAGE", "German Sub")
    monkeypatch.setenv("ANIWORLD_PROVIDER", "filemoon")
    posted = []
    url = "https://aniworld.to/anime/stream/a/staffel-1/episode-1"
    code, _, _ = _run(["queue", "add", url, "--title", "A"], _add_transport(posted))
    assert code == 0
    assert posted[0]["language"] == "German Sub"
    assert posted[0]["provider"] == "Filemoon"
    posted.clear()
    _run(["queue", "add", url, "-p", "VOE", "-l", "en"], _add_transport(posted))
    assert (posted[0]["language"], posted[0]["provider"]) == ("English Sub", "VOE")


def test_queue_add_help_names_the_defaults(capsys):
    from aniworld_plus.cli import commands

    assert commands.run(["queue", "add", "--help"]) == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "ANIWORLD_LANGUAGE" in text and "ANIWORLD_PROVIDER" in text


@pytest.mark.parametrize("key", ["MY KEY", "ÄÖÜ", "1ABC", "A-B=C"])
def test_config_set_force_refuses_odd_keys(key):
    code, _, err = _run(["config", "set", key, "1", "--force"], _no_server)
    assert code == 2 and "not a valid key" in err


@pytest.mark.parametrize("value", ["0", "-3", "x"])
def test_search_limit_must_be_positive(value, capsys):
    from aniworld_plus.cli import commands

    assert commands.run(["search", "x", "--limit", value]) == 2


def test_library_timeout_implies_wait():
    calls = []

    def transport(method, url, headers, body, timeout):
        calls.append((method, url))
        if method == "POST":
            return 200, b'{"ok": true}'
        return 200, b'{"running": false, "report": {"checked": 1, "complete": 1}}'

    code, _, _ = _run(["library", "check", "--timeout", "30"], transport)
    assert code == 0
    assert any(m == "GET" and "check/status" in u for m, u in calls)
    assert _run(["library", "check", "--timeout", "0"], transport)[0] == 2


def test_completion_json():
    code, out, _ = _run(["completion", "bash", "--json"], _no_server)
    data = json.loads(out)
    assert code == 0 and data["shell"] == "bash" and "complete -o" in data["script"]


def test_broken_pipe_is_a_quiet_exit_0(tmp_path, monkeypatch):
    import io

    from aniworld_plus.cli import commands
    from aniworld_plus.cli.commands import config as cfg
    from aniworld_plus.cli.ui import Output

    class Closed(io.StringIO):
        def write(self, text):
            raise BrokenPipeError

    env = tmp_path / ".env"
    env.write_text("ANIWORLD_LANGUAGE=x\n")
    monkeypatch.setattr(cfg, "_paths", lambda: (tmp_path, env))
    out = Output(file=Closed(), err_file=io.StringIO(), width=80)
    assert commands.run(["config", "show", "--all"], output=out) == 0
    assert out.err_file.getvalue() == ""


def test_https_against_plain_http_says_so(make_server):
    server, _ = make_server({"/api/ping": (200, {"ok": True}, {})})
    port = server.server_address[1]
    with pytest.raises(ServerUnreachable) as caught:
        Client(f"https://127.0.0.1:{port}").get("ping")
    assert "http://" in caught.value.reason
    assert len(caught.value.reason) < 80


def test_single_failed_url_is_only_in_the_summary(capsys):
    from aniworld_plus.models.common.batch import run_batch

    def run(url):
        raise ValueError("Unsupported URL: notaurl")

    run_batch(["notaurl"], "download", run, str)
    captured = capsys.readouterr()
    assert captured.out.count("Unsupported URL") == 1
    assert "Unsupported URL" not in captured.err
