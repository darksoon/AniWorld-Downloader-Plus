"""The new `aniworld <command>` tree: dispatch, every command, and the output modes.

Commands run against the real API through Flask's test client where that is
practical, and against a canned fake server where the state is hard to build
(a running download, a finished library check).
"""

import io
import json
import re
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from aniworld_plus import __main__ as main_module
from aniworld_plus.cli import commands, find_command
from aniworld_plus.cli.client import ApiError, Client, ServerUnreachable
from aniworld_plus.cli.ui import Output, ago, duration, size

ANSI = re.compile(r"\x1b\[")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def flask_transport(test_client):
    def transport(method, url, headers, body, timeout):
        parts = urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        response = test_client.open(path, method=method, headers=headers, data=body)
        return response.status_code, response.data

    return transport


class FakeServer:
    """Routes (method, path) to canned answers and records every call."""

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        parts = urlsplit(url)
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        data = json.loads(body) if body else None
        self.calls.append((method, parts.path, params, data, headers))
        answer = self.routes.get((method, parts.path))
        if answer is None:
            return 404, b'{"error": "not found"}'
        if callable(answer):
            answer = answer(params, data)
        status, payload = answer if isinstance(answer, tuple) else (200, answer)
        return status, json.dumps(payload).encode()

    def posted(self, path):
        return [c[3] for c in self.calls if c[0] == "POST" and c[1] == path]


def run_cli(argv, transport, *, terminal=False, json_mode=False, width=120):
    out = Output(
        file=io.StringIO(),
        err_file=io.StringIO(),
        width=width,
        force_terminal=terminal,
        json_mode=json_mode,
    )
    code = commands.run(
        argv,
        output=out,
        client_factory=lambda args: Client(
            "http://test", args.api_key, transport=transport
        ),
    )
    return code, out.file.getvalue(), out.err_file.getvalue()


@pytest.fixture
def api(client):
    return flask_transport(client)


@pytest.fixture(autouse=True)
def no_tty_stdin(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO())


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "index"),
    [
        (["queue"], 0),
        (["--json", "queue"], 1),
        (["--server", "http://x:1", "library", "missing"], 2),
        (["--server=http://x:1", "history"], 1),
        (["https://aniworld.to/anime/stream/naruto"], None),
        (["-a", "Watch", "queue"], None),
        (["-w"], None),
        ([], None),
    ],
)
def test_find_command(argv, index):
    assert find_command(argv) == index


def test_subcommands_go_to_the_new_tree(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "aniworld_plus.cli.main", lambda argv: seen.setdefault("argv", argv) and 0
    )
    monkeypatch.setattr(main_module, "_classic", lambda: pytest.fail("classic ran"))
    main_module.main(["queue", "--json"])
    assert seen["argv"] == ["queue", "--json"]


def test_urls_stay_with_the_classic_cli(monkeypatch):
    monkeypatch.setattr(main_module, "_classic", lambda: 7)
    assert main_module.main(["https://aniworld.to/anime/stream/naruto"]) == 7
    assert main_module.main(["-w", "--no-browser"]) == 7


@pytest.mark.parametrize("argv", [["--help"], ["help"], ["-h"]])
def test_help_shows_classic_usage_and_the_commands(monkeypatch, capsys, argv):
    monkeypatch.setattr(sys, "argv", ["aniworld", *argv])
    assert main_module.main(argv) == 0
    text = capsys.readouterr().out
    assert "usage: aniworld" in text
    assert "--no-menu" in text
    assert "Commands" in text
    for name in ("queue", "library", "history", "doctor"):
        assert f"  {name}" in text
    assert not ANSI.search(text)  # not a terminal


def test_help_for_one_command(capsys):
    assert main_module.main(["help", "queue"]) == 0
    text = capsys.readouterr().out
    assert "clear-completed" in text
    assert "--watch" in text


def test_usage_errors_exit_2(api):
    assert run_cli(["queue", "--status", "nonsense"], api)[0] == 2
    assert run_cli(["queue", "retry"], api)[0] == 2
    assert run_cli(["library", "queue-missing"], api)[0] == 2


# ---------------------------------------------------------------------------
# queue
# ---------------------------------------------------------------------------
def test_queue_lists_groups_like_the_web_ui(api, queue_item):
    from aniworld_plus.web import db

    queue_item("Waiting Show", episodes=["a", "b"])
    parked = queue_item("Parked Show")
    done = queue_item("Done Show")
    with db.session() as conn:
        conn.execute("UPDATE download_queue SET parked = 1 WHERE id = ?", (parked,))
        conn.execute(
            "UPDATE download_queue SET status = 'completed',"
            " completed_at = CURRENT_TIMESTAMP WHERE id = ?",
            (done,),
        )
    code, out, _ = run_cli(["queue"], api)
    assert code == 0
    assert out.index("Waiting") < out.index("Needs attention") < out.index("Done")
    assert "Waiting Show" in out
    assert "2 episodes" in out
    assert f"aniworldplus queue unpark {parked}" in out
    assert "[parked]" in out  # plain chips when not a terminal
    assert not ANSI.search(out)


def test_queue_json_and_status_filter(api, queue_item):
    from aniworld_plus.web import db

    queue_item("One")
    parked = queue_item("Two")
    with db.session() as conn:
        conn.execute("UPDATE download_queue SET parked = 1 WHERE id = ?", (parked,))
    code, out, _ = run_cli(["queue", "--status", "parked", "--json"], api)
    assert code == 0
    data = json.loads(out)
    assert [item["title"] for item in data["items"]] == ["Two"]
    assert "pause" in data and "counts" in data


def test_queue_running_row_shows_progress():
    from aniworld_plus.cli.commands.queue import render

    out = Output(file=io.StringIO(), width=120, force_terminal=False)
    data = {
        "items": [
            {
                "id": 3,
                "title": "Frieren",
                "status": "running",
                "total_episodes": 20,
                "current_episode": 7,
                "language": "German Dub",
                "provider": "VOE",
            }
        ],
        "ffmpeg_progress": {
            "active": True,
            "percent": 50.0,
            "bytes_done": 500 * 1024**2,
            "bytes_total": 1000 * 1024**2,
            "bytes_total_exact": True,
            "eta_seconds": 125,
            "bandwidth": "4.2 MB/s",
        },
        "pause": {"blocked": None},
        "counts": {"running": 1},
    }
    out.print(render(out, data))
    text = out.file.getvalue()
    assert "Downloading" in text
    assert "episode 8 of 20" in text
    assert "500 MB / 1000 MB" in text
    assert "~2 min 5 s left" in text
    assert "############" in text  # ASCII bar when plain
    assert " 50%" in text


def test_queue_add_expands_a_series_url():
    server = FakeServer(
        {
            ("GET", "/api/seasons"): {
                "seasons": [
                    {"url": "https://aniworld.to/anime/stream/x/staffel-1"},
                    {
                        "url": "https://aniworld.to/anime/stream/x/filme",
                        "are_movies": True,
                    },
                ]
            },
            ("GET", "/api/episodes"): {
                "episodes": [
                    {
                        "url": "https://aniworld.to/anime/stream/x/staffel-1/episode-1",
                        "available_languages": ["German Dub", "German Sub"],
                    },
                    {
                        "url": "https://aniworld.to/anime/stream/x/staffel-1/episode-2",
                        "available_languages": ["German Sub"],
                    },
                ]
            },
            ("GET", "/api/series"): {"title": "X Show"},
            ("POST", "/api/download"): {"queue_id": 9, "queued": 1, "skipped": 0},
        }
    )
    code, out, err = run_cli(
        [
            "queue",
            "add",
            "https://aniworld.to/anime/stream/x",
            "-l",
            "de",
            "-p",
            "Vidmoly",
        ],
        server,
    )
    assert code == 0, err
    body = server.posted("/api/download")[0]
    assert body["title"] == "X Show"
    assert body["language"] == "German Dub"
    assert body["provider"] == "Vidmoly"
    assert body["series_url"] == "https://aniworld.to/anime/stream/x"
    # episode 2 is not out in German Dub; the films season is left out
    assert body["episodes"] == [
        "https://aniworld.to/anime/stream/x/staffel-1/episode-1"
    ]
    assert "#9" in out
    episode_calls = [c for c in server.calls if c[1] == "/api/episodes"]
    assert len(episode_calls) == 1


def test_queue_add_episode_url_goes_straight_to_the_queue(api):
    from aniworld_plus.web import db

    url = "https://aniworld.to/anime/stream/naruto/staffel-2/episode-3"
    code, out, _ = run_cli(
        ["queue", "add", url, "--title", "Naruto", "-l", "German Sub", "--json"], api
    )
    assert code == 0
    data = json.loads(out)
    assert data["ok"] is True
    item = db.get_queue_item(data["results"][0]["queue_id"])
    assert item["series_url"] == "https://aniworld.to/anime/stream/naruto"
    assert item["language"] == "German Sub"
    # the second time it is already queued: a warning, not a failure
    code, out, err = run_cli(
        ["queue", "add", url, "--title", "Naruto", "-l", "ger-sub"], api
    )
    assert code == 0
    assert "already in the queue" in err


def test_queue_add_rejects_unknown_language(api):
    code, _, err = run_cli(["queue", "add", "https://a.to/x", "-l", "klingon"], api)
    assert code == 2
    assert "unknown language" in err


def test_queue_pause_resume_window():
    state = {"paused": False, "window": "", "blocked": None}

    def pause(params, body):
        if "paused" in body:
            state["paused"] = body["paused"]
            state["blocked"] = (
                {"reason": "manual", "until": None} if body["paused"] else None
            )
        if "window" in body:
            state["window"] = body["window"]
        return dict(state)

    server = FakeServer(
        {
            ("POST", "/api/queue/pause"): pause,
            ("GET", "/api/queue/pause"): lambda p, b: dict(state),
            ("GET", "/api/queue/counts"): {"counts": {"queued": 2}},
        }
    )
    assert run_cli(["queue", "pause"], server)[0] == 0
    assert state["paused"] is True
    code, out, _ = run_cli(["queue", "status"], server)
    assert code == 0 and "paused" in out and "by hand" in out
    assert run_cli(["queue", "resume"], server)[0] == 0
    assert state["paused"] is False
    assert run_cli(["queue", "window", "01:00-07:00"], server)[0] == 0
    assert state["window"] == "01:00-07:00"
    assert run_cli(["queue", "window", "off"], server)[0] == 0
    assert state["window"] == ""
    assert run_cli(["queue", "window", "25:00-07:00"], server)[0] == 2
    assert run_cli(["queue", "window", "07:00-07:00"], server)[0] == 2


def test_destructive_actions_need_yes_without_a_terminal(api, queue_item):
    from aniworld_plus.web import db

    ident = queue_item("Keep Me")
    code, _, err = run_cli(["queue", "rm", str(ident)], api)
    assert code == 2
    assert "--yes" in err
    assert db.get_queue_item(ident) is not None
    code, _, _ = run_cli(["queue", "rm", str(ident), "--yes"], api)
    assert code == 0
    assert db.get_queue_item(ident) is None


def test_cancel_retry_and_clear_completed(api, queue_item):
    from aniworld_plus.web import db

    ident = queue_item("Cancel Me")
    assert run_cli(["queue", "cancel", str(ident), "-y"], api)[0] == 0
    assert db.get_queue_item(ident)["status"] == "cancelled"
    assert run_cli(["queue", "retry", str(ident)], api)[0] == 0
    assert db.get_queue_item(ident)["status"] == "queued"
    code, _, err = run_cli(["queue", "unpark", str(ident)], api)
    assert code == 1
    assert "not parked" in err
    code, out, _ = run_cli(["queue", "retry", "99999", "--json"], api)
    assert code == 1
    assert json.loads(out)["results"][0]["ok"] is False
    assert run_cli(["queue", "clear-completed", "--yes"], api)[0] == 0


def test_server_unreachable_exits_3():
    def down(*args):
        raise ServerUnreachable("http://127.0.0.1:8080", "connection refused")

    code, _, err = run_cli(["queue"], down)
    assert code == 3
    assert "not reachable" in err
    assert "aniworldplus -w" in err
    code, out, _ = run_cli(["queue"], down, json_mode=True)
    assert code == 3
    assert json.loads(out)["ok"] is False


def test_api_key_is_sent_as_header():
    server = FakeServer(
        {
            ("GET", "/api/queue/pause"): {"blocked": None},
            ("GET", "/api/queue/counts"): {"counts": {}},
        }
    )
    run_cli(["queue", "status", "--api-key", "awd_secret"], server)
    assert server.calls[0][4]["X-API-Key"] == "awd_secret"


def test_auth_errors_get_a_hint():
    server = FakeServer(
        {("GET", "/api/queue"): (401, {"error": "Authentication required"})}
    )
    code, _, err = run_cli(["queue"], server)
    assert code == 1
    assert "API key" in err


# ---------------------------------------------------------------------------
# library
# ---------------------------------------------------------------------------
def report(**overrides):
    rows = [
        {
            "folder": "Frieren",
            "where": "Default",
            "matched_title": "Frieren: Beyond Journey's End",
            "have": 8,
            "online_total": 38,
            "missing": 4,
            "missing_episodes": [
                f"https://aniworld.to/anime/stream/frieren/staffel-1/episode-{n}"
                for n in (6, 7, 11, 12)
            ]
            + ["https://aniworld.to/anime/stream/frieren/staffel-2/episode-1"][:0],
            "status": "incomplete",
        },
        {
            "folder": "Dandadan",
            "where": "Default",
            "have": 24,
            "online_total": 24,
            "missing": 0,
            "missing_episodes": [],
            "status": "complete",
            "problems": [
                {
                    "episode": "S01E07",
                    "file": "a.mkv",
                    "kind": "broken",
                    "reason": "no-audio",
                }
            ],
        },
    ]
    base = {
        "finished_at": "2026-12-17T10:00:00+00:00",
        "checked": 2,
        "complete": 1,
        "incomplete": 1,
        "missing_episodes": 4,
        "problem_titles": 1,
        "unmatched": 0,
        "results": rows,
    }
    base.update(overrides)
    return base


def test_library_check_wait_exit_codes(monkeypatch):
    monkeypatch.setattr("aniworld_plus.cli.commands.library.time.sleep", lambda s: None)
    polls = iter(
        [
            {"running": True, "progress": {"done": 1, "total": 2}},
            {"running": False, "report": report()},
        ]
    )
    server = FakeServer(
        {
            ("POST", "/api/library/check"): {"ok": True, "started": True},
            ("GET", "/api/library/check/status"): lambda p, b: next(polls),
        }
    )
    code, out, _ = run_cli(["library", "check", "--wait", "--refresh"], server)
    assert code == 1  # gaps
    assert server.posted("/api/library/check") == [{"refresh": True}]
    assert "Frieren" in out

    clean = report(incomplete=0, missing_episodes=0, results=[])
    server = FakeServer(
        {
            ("POST", "/api/library/check"): (409, {"error": "already running"}),
            ("GET", "/api/library/check/status"): {"running": False, "report": clean},
        }
    )
    assert run_cli(["library", "check", "--wait"], server)[0] == 0
    # without --wait a running check is a problem to report
    assert run_cli(["library", "check"], server)[0] == 1


def test_library_missing_lists_and_compresses_ranges():
    server = FakeServer({("GET", "/api/library/check/status"): {"report": report()}})
    code, out, _ = run_cli(["library", "missing"], server)
    assert code == 1
    assert "4 in 1 of 2 titles" in out
    code, out, _ = run_cli(["library", "missing", "--folder", "frier"], server)
    assert code == 1
    assert "E06–E07, E11–E12" in out
    code, out, _ = run_cli(["library", "missing", "--json"], server)
    assert json.loads(out)["titles"][0]["folder"] == "Frieren"


def test_library_switched_off_and_no_report():
    server = FakeServer()
    code, _, err = run_cli(["library", "missing"], server)
    assert code == 1 and "switched off" in err
    server = FakeServer({("GET", "/api/library/check/status"): {"report": None}})
    code, _, err = run_cli(["library"], server)
    assert code == 1 and "library check --wait" in err


def test_library_queue_missing(monkeypatch):
    server = FakeServer(
        {
            ("GET", "/api/library/check/status"): {"report": report()},
            ("POST", "/api/library/queue-missing"): {
                "ok": True,
                "status": "queued",
                "episodes": 4,
                "language": "German Dub",
            },
            ("GET", "/api/library/queue-all-missing"): {
                "titles": [
                    {
                        "folder": "Frieren",
                        "where": "Default",
                        "missing": 4,
                        "title": "F",
                    }
                ],
                "episodes": 4,
                "skipped": 0,
            },
            ("POST", "/api/library/queue-all-missing"): {
                "queued": 4,
                "titles": 1,
                "results": [{"folder": "Frieren", "queued": 4}],
            },
        }
    )
    code, out, _ = run_cli(["library", "queue-missing", "--folder", "Frieren"], server)
    assert code == 0 and "4 episode(s) queued" in out
    assert server.posted("/api/library/queue-missing") == [
        {"folder": "Frieren", "where": "Default"}
    ]
    assert run_cli(["library", "queue-missing", "--all"], server)[0] == 2
    assert server.posted("/api/library/queue-all-missing") == []
    assert run_cli(["library", "queue-missing", "--all", "--yes"], server)[0] == 0
    assert server.posted("/api/library/queue-all-missing") == [{}]


def test_library_health():
    server = FakeServer(
        {
            ("GET", "/api/library/check/status"): {
                "report": report(),
                "auto_repair": True,
            }
        }
    )
    code, out, _ = run_cli(["library", "health"], server)
    assert code == 1
    assert "S01E07" in out and "no audio" in out and "[broken]" in out


def test_library_status_against_the_real_api(api, monkeypatch):
    from aniworld_plus.web import completeness

    monkeypatch.setenv("ANIWORLD_ENABLE_LIBRARY", "1")
    monkeypatch.setattr(completeness, "_load_report", lambda: report())
    monkeypatch.setitem(completeness._state, "report", None)
    code, out, _ = run_cli(["library", "--json"], api)
    if (
        code == 1 and "switched off" in out
    ):  # pragma: no cover - library flag read at start
        pytest.skip("library disabled in this app")
    assert code == 0
    assert json.loads(out)["report"]["checked"] == 2


# ---------------------------------------------------------------------------
# history
# ---------------------------------------------------------------------------
def test_history_list_and_filters(api):
    from aniworld_plus.web import db, history

    history.record(
        queue_id=1,
        item={
            "title": "X Show",
            "series_url": "https://aniworld.to/anime/stream/x",
            "language": "German Dub",
        },
        episode_url="https://aniworld.to/anime/stream/x/staffel-1/episode-1",
        status="ok",
        hoster="VOE",
        seconds=200,
    )
    with db.session() as conn:
        conn.execute("UPDATE homelab_download_history SET size = ?", (300 * 1024**2,))
    code, out, _ = run_cli(["history", "--limit", "5"], api)
    assert code == 0
    assert "X Show" in out and "300 MB" in out and "[done]" in out and "S01E01" in out
    code, out, _ = run_cli(["history", "--status", "failed", "--json"], api)
    assert json.loads(out)["items"] == []
    assert run_cli(["history", "--status", "weird"], api)[0] == 2


def test_history_stats_chart():
    server = FakeServer(
        {
            ("GET", "/api/history/range"): {
                "range": "week",
                "unit": "day",
                "today": "2026-12-16",
                "start": "2026-12-14",
                "end": "2026-12-20",
                "buckets": [
                    {
                        "date": "2026-12-14",
                        "episodes": 6,
                        "bytes": 2 * 1024**3,
                        "future": False,
                    },
                    {
                        "date": "2026-12-15",
                        "episodes": 3,
                        "bytes": 1024**3,
                        "future": False,
                    },
                    {"date": "2026-12-16", "episodes": 0, "bytes": 0, "future": False},
                    {"date": "2026-12-17", "episodes": 0, "bytes": 0, "future": True},
                ],
                "totals": {
                    "episodes": 9,
                    "bytes": 3 * 1024**3,
                    "failed": 1,
                    "rate": 90,
                },
                "hosters": [
                    {
                        "hoster": "VOE",
                        "ok": 9,
                        "failed": 1,
                        "rate": 90,
                        "bytes_per_s": 2 * 1024**2,
                    }
                ],
            },
            ("GET", "/api/history/stats"): {
                "total": {"episodes": 100, "bytes": 1024**4}
            },
        }
    )
    code, out, _ = run_cli(["history", "stats", "--range", "week"], server)
    assert code == 0
    assert "Mon 14.12" in out and "Tue 15.12" in out
    lines = {
        line.split()[1]: line
        for line in out.splitlines()
        if line.startswith(("Mon", "Tue"))
    }
    assert lines["14.12"].count("#") == 2 * lines["15.12"].count("#")
    assert "VOE" in out and "2.0 MB/s" in out
    assert server.calls[0][2] == {"range": "week"}
    code, out, _ = run_cli(["history", "stats", "--json"], server)
    assert json.loads(out)["range"]["totals"]["episodes"] == 9


# ---------------------------------------------------------------------------
# autosync
# ---------------------------------------------------------------------------
def test_autosync_off_is_a_friendly_message(api):
    code, _, err = run_cli(["autosync"], api)
    assert code == 1
    assert "switched off" in err


def test_autosync_status_run_preview():
    server = FakeServer(
        {
            ("GET", "/api/autosync/status"): {
                "enabled": True,
                "schedule": "Every day",
                "last_run": "2026-12-16T20:00:00+00:00",
                "next_run": "2099-01-01T00:00:00+00:00",
                "last_report": {
                    "checked": 2,
                    "queued": 1,
                    "results": [
                        {"title": "A", "status": "queued", "episodes": 2},
                        {"title": "B", "status": "up-to-date"},
                    ],
                },
            },
            ("POST", "/api/autosync/run"): {"ok": True, "started": True},
            ("POST", "/api/autosync/preview"): {
                "checked": 1,
                "would_queue": 1,
                "episodes": 3,
                "results": [{"title": "C", "status": "would-queue", "episodes": 3}],
            },
        }
    )
    code, out, _ = run_cli(["autosync", "status"], server)
    assert code == 0 and "Every day" in out and "up to date" in out
    assert run_cli(["autosync", "run"], server)[0] == 0
    code, out, _ = run_cli(["autosync", "preview"], server)
    assert code == 0 and "would queue 3 episodes" in out


# ---------------------------------------------------------------------------
# search, doctor, config, version, completion
# ---------------------------------------------------------------------------
def test_search_uses_the_local_site_search(monkeypatch):
    from aniworld_plus.web import sitesearch

    calls = []

    def fake(site, term, raise_errors=False):
        calls.append((site, term))
        if site == "sto":
            raise ConnectionError("down")
        return [{"title": f"{term} on {site}", "url": f"https://{site}/x"}]

    monkeypatch.setattr(sitesearch, "search", fake)
    code, out, _ = run_cli(
        ["search", "one", "piece", "--json", "--site", "aniworld,sto"], None
    )
    data = json.loads(out)
    assert code == 0
    assert calls == [("aniworld", "one piece"), ("sto", "one piece")]
    assert data["results"][0]["title"] == "one piece on aniworld"
    assert data["errors"]["sto"] == "site not reachable"
    monkeypatch.setattr(sitesearch, "search", lambda *a, **k: [])
    assert run_cli(["search", "nothing"], None)[0] == 1
    assert run_cli(["search", "x", "--site", "nope"], None)[0] == 2


def test_doctor(monkeypatch):
    from aniworld_plus.cli.commands import doctor

    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        doctor, "_first_line", lambda cmd: "ffmpeg version 7.1 Copyright"
    )
    server = FakeServer(
        {
            ("GET", "/api/ping"): {
                "ok": True,
                "version": "1.0",
                "method": "open",
                "scope": "admin",
            },
            ("GET", "/api/health"): (
                503,
                {
                    "ok": False,
                    "worker_alive": False,
                    "problems": ["queue worker is not running"],
                    "disks": [{"label": "Default", "free_gb": 100.0, "low": False}],
                },
            ),
        }
    )
    code, out, _ = run_cli(["doctor", "--offline", "--json"], server)
    data = json.loads(out)
    assert code == 1  # the worker is down
    by_name = {c["name"]: c for c in data["checks"]}
    assert by_name["ffmpeg"]["status"] == "ok"
    assert by_name["queue worker"]["status"] == "fail"
    assert by_name["latest release"]["status"] == "skip"
    assert by_name["server: Default"]["status"] == "ok"

    def down(*args):
        raise ServerUnreachable("http://x", "connection refused")

    code, out, _ = run_cli(["doctor", "--offline"], down)
    assert code == 1
    assert "reachable" in out and "[fail]" in out


def test_config_commands(monkeypatch, tmp_path):
    from aniworld_plus.cli.commands import config as cfg

    env = tmp_path / ".env"
    env.write_text("ANIWORLD_LANGUAGE='German Dub'\nANIWORLD_WEB_ADMIN_PASS=hunter2\n")
    monkeypatch.setattr(cfg, "_paths", lambda: (tmp_path, env))
    code, out, _ = run_cli(["config", "path"], None)
    assert out.strip() == str(env)
    code, out, _ = run_cli(["config", "show"], None)
    assert "German Dub" in out and "hunter2" not in out and cfg.MASK in out
    # piped, a masked secret would be read as the value: refuse instead
    code, out, err = run_cli(["config", "get", "web_admin_pass"], None)
    assert code == 1 and out == "" and "--reveal" in err
    code, out, _ = run_cli(["config", "get", "web_admin_pass", "--reveal"], None)
    assert code == 0 and out.strip() == "hunter2"
    _, out, _ = run_cli(["config", "get", "language"], None)
    assert out.strip() == "German Dub"
    assert run_cli(["config", "set", "language", "German Sub"], None)[0] == 0
    assert "ANIWORLD_LANGUAGE='German Sub'" in env.read_text()
    assert "hunter2" in env.read_text()  # other lines kept
    assert run_cli(["config", "set", "NOT_A_KEY", "1"], None)[0] == 2
    assert run_cli(["config", "set", "language", "${HOME}"], None)[0] == 2


def test_version_and_completion():
    code, out, _ = run_cli(["version", "--json"], None)
    assert code == 0 and "version" in json.loads(out)
    code, out, _ = run_cli(["version", "--short"], None)
    assert out.strip()
    code, out, _ = run_cli(["completion", "bash"], None)
    assert "complete -o default -F _aniworld aniworld" in out
    assert "clear-completed" in out
    code, out, _ = run_cli(["completion", "zsh"], None)
    assert "#compdef aniworld" in out


def test_release_comparison():
    from aniworld_plus.cli.versioninfo import compare

    assert compare("5.8.4+local46", "5.8.4") == 0
    assert compare("5.8.3+local9", "5.8.4") == -1
    assert compare("5.9.0", "5.8.4") == 1
    assert compare("weird", "5.8.4") is None


# ---------------------------------------------------------------------------
# Output modes
# ---------------------------------------------------------------------------
def queue_server():
    return FakeServer(
        {
            ("GET", "/api/queue"): {
                "items": [
                    {
                        "id": 1,
                        "title": "Show",
                        "status": "queued",
                        "total_episodes": 2,
                        "language": "German Dub",
                        "provider": "VOE",
                    }
                ],
                "pause": {"blocked": None},
                "counts": {"queued": 1},
                "ffmpeg_progress": {},
            }
        }
    )


def test_terminal_output_is_coloured():
    code, out, _ = run_cli(["queue"], queue_server(), terminal=True)
    assert code == 0
    assert ANSI.search(out)
    assert "\x1b[38;2;167;139;250m" in out or "167;139;250" in out  # brand violet


def test_no_color_removes_escapes(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    code, out, _ = run_cli(["queue"], queue_server(), terminal=True)
    assert code == 0
    assert not ANSI.search(out)
    assert "Show" in out


def test_no_color_flag(monkeypatch):
    out = Output(file=io.StringIO(), force_terminal=True, no_color=True)
    assert out.color is False
    assert out.chip("complete").plain == "[complete]"


def test_piped_output_is_plain():
    _, out, _ = run_cli(["queue"], queue_server(), terminal=False)
    assert not ANSI.search(out)
    assert "Waiting" in out


def test_json_output_is_only_json():
    code, out, _ = run_cli(["queue", "--json"], queue_server(), terminal=True)
    assert code == 0
    assert json.loads(out)["items"][0]["title"] == "Show"
    assert not ANSI.search(out)


def test_narrow_terminal_does_not_break(monkeypatch):
    code, out, _ = run_cli(["queue"], queue_server(), terminal=True, width=40)
    assert code == 0
    for line in ANSI.sub("", re.sub(r"\x1b\[[0-9;]*m", "", out)).splitlines():
        assert len(line) <= 40


def test_format_helpers():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    assert size(None) == "–"
    assert size(512) == "512 B"
    assert size(300 * 1024**2) == "300 MB"
    assert size(1.5 * 1024**3) == "1.5 GB"
    assert duration(45) == "45 s"
    assert duration(196) == "3 min 16 s"
    assert duration(3960) == "1 h 06 min"
    assert ago(now - timedelta(seconds=10), now) == "just now"
    assert ago("2026-12-17 11:56:00", now) == "4 min ago"
    assert ago(now - timedelta(hours=26), now) == "yesterday"
    assert ago(now + timedelta(hours=2), now) == "in 2 h"
    assert ago(None, now) == "–"


def test_banner_variants():
    from aniworld_plus.ascii import logo, render_logo

    plain = render_logo("1.2.3", color=False, unicode=True)
    assert "AniWorld-Downloader Plus" in plain and "v1.2.3" in plain
    assert "↓" in plain and not ANSI.search(plain)
    ascii_only = render_logo("1.2.3", color=False, unicode=False)
    assert ascii_only.isascii()
    coloured = render_logo("1.2.3", color=True, unicode=True)
    assert ANSI.search(coloured)
    assert max(len(line) for line in plain.splitlines()) <= 80
    assert "AniWorld-Downloader" in logo.rich_text("1").plain


def test_client_reports_non_json_errors():
    client = Client("http://x", transport=lambda *a: (500, b"<html>boom</html>"))
    with pytest.raises(ApiError) as exc:
        client.get("queue")
    assert exc.value.status == 500
