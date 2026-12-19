"""Regression tests for the classic CLI core (review bugs 1.1-1.12 + usability)."""

import logging
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from aniworld_plus import appinfo, arguments, console_messages, entry, menu, search
from aniworld_plus import logger as app_logger
from aniworld_plus.env import merge_env, persist_env_values
from aniworld_plus.errors import OperationCancelled
from aniworld_plus.models.common.batch import EpisodesFailed, run_batch, run_each

SOURCE = Path(__file__).resolve().parents[1] / "src" / "aniworld_plus"
SERIES = "https://aniworld.to/anime/stream/example"
SEASON = SERIES + "/staffel-1"
EPISODE = SEASON + "/episode-1"


def run_cli(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["aniworld", *argv])
    return entry.aniworld()


class Episode:
    def __init__(self, number, fail=None, path=None):
        self.episode_number = number
        self.season = SimpleNamespace(season_number=1)
        self.url = f"{SEASON}/episode-{number}"
        self.fail = fail
        self.ran = []
        self._episode_path = path

    def download(self):
        self.ran.append("download")
        if self.fail:
            raise self.fail

    def watch(self):
        self.ran.append("watch")


class Season:
    def __init__(self, episodes):
        self.episodes = episodes

    def download(self):
        return run_each(self.episodes, "download")


# ---------------------------------------------------------------------------
# 1.1 log file: append, rotation, config dir, nothing touched by --help
# ---------------------------------------------------------------------------
def test_log_file_appends_and_rotates(tmp_path):
    path = tmp_path / "logs" / "aniworld.log"
    path.parent.mkdir()
    path.write_text("earlier run\n", encoding="utf-8")
    handler = app_logger.AppLogFileHandler(path)
    try:
        assert handler.mode == "a"
        assert handler.maxBytes == app_logger.LOG_MAX_BYTES > 0
        assert handler.backupCount >= 1
        record = logging.LogRecord(
            "aniworld", logging.ERROR, __file__, 1, "new", None, None
        )
        handler.emit(record)
    finally:
        handler.close()
    text = path.read_text(encoding="utf-8")
    assert text.startswith("earlier run\n")
    assert "new" in text


def test_log_file_is_created_only_when_something_is_logged(tmp_path):
    path = tmp_path / "sub" / "aniworld.log"
    handler = app_logger.AppLogFileHandler(path)
    handler.close()
    assert not path.parent.exists()


def test_log_falls_back_to_temp_when_config_dir_is_unwritable(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    monkeypatch.setattr(app_logger.tempfile, "gettempdir", lambda: str(tmp_path))
    handler = app_logger.AppLogFileHandler(blocker / "aniworld.log")
    try:
        record = logging.LogRecord(
            "aniworld", logging.ERROR, __file__, 1, "x", None, None
        )
        handler.emit(record)
        assert Path(handler.baseFilename).parent == tmp_path
        assert Path(handler.baseFilename).read_text(encoding="utf-8").strip()
    finally:
        handler.close()


def test_log_lives_in_the_config_dir_and_cli_runs_use_their_own_file(tmp_path):
    previous = app_logger._log_state["dir"]
    try:
        # config.py hands over the resolved app dir at import time.
        app_logger.set_log_directory(tmp_path)
        assert app_logger.log_file_path() == tmp_path / "aniworld.log"
        app_logger.use_log_file(app_logger.CLI_LOG_FILE_NAME)
        assert app_logger.log_file_path() == tmp_path / "aniworld-cli.log"
    finally:
        app_logger.use_log_file(app_logger.LOG_FILE_NAME)
        app_logger.set_log_directory(previous)


def test_config_points_the_log_at_its_directory():
    text = (SOURCE / "config.py").read_text(encoding="utf-8")
    assert "set_log_directory(ANIWORLD_CONFIG_DIR)" in text


@pytest.mark.parametrize("flag", ["--help", "--version", "-V", "--examples"])
def test_info_flags_do_not_create_or_touch_anything(tmp_path, flag):
    home = tmp_path / "home"
    home.mkdir()
    temp = tmp_path / "tmp"
    temp.mkdir()
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANIWORLD_", "MANGAFIRE_"))
    }
    env.update(HOME=str(home), USERPROFILE=str(home), TMPDIR=str(temp))
    env["PYTHONPATH"] = os.pathsep.join([str(SOURCE.parent), env.get("PYTHONPATH", "")])
    done = subprocess.run(
        [sys.executable, "-m", "aniworld_plus", flag],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip()
    assert list(home.iterdir()) == []
    assert list(temp.iterdir()) == []


# ---------------------------------------------------------------------------
# 1.2 .env writes: only on change, atomic, private, locked, unknown keys kept
# ---------------------------------------------------------------------------
@pytest.fixture
def template(tmp_path):
    example = tmp_path / "example"
    example.write_text("# comment\nANIWORLD_A=1\nANIWORLD_B=2\n", encoding="utf-8")
    return example


def test_merge_keeps_unknown_keys_and_is_stable(tmp_path, template):
    env = tmp_path / ".env"
    env.write_text("ANIWORLD_A=5\nMY_OWN_SETTING='x y'\nANIWORLD_OLD=3\n")
    merge_env(template, env)
    text = env.read_text()
    assert "ANIWORLD_A=5" in text
    assert "ANIWORLD_B=2" in text
    assert "MY_OWN_SETTING='x y'" in text
    assert "ANIWORLD_OLD=3" in text
    first = text
    merge_env(template, env)
    assert env.read_text() == first


def test_merge_does_not_rewrite_an_unchanged_file(tmp_path, template):
    env = tmp_path / ".env"
    merge_env(template, env)
    before = env.stat()
    merge_env(template, env)
    after = env.stat()
    assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)


def test_persist_does_not_rewrite_when_the_value_is_the_same(tmp_path):
    env = tmp_path / ".env"
    assert persist_env_values(env, {"ANIWORLD_A": "1"}) is True
    before = env.stat()
    assert persist_env_values(env, {"ANIWORLD_A": "1"}) is False
    assert env.stat().st_ino == before.st_ino


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_rewritten_env_is_private_and_replaced_atomically(tmp_path, template):
    env = tmp_path / ".env"
    env.write_text("ANIWORLD_A=7\n")
    os.chmod(env, 0o644)
    inode = env.stat().st_ino
    merge_env(template, env)
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert env.stat().st_ino != inode  # a new file was moved into place
    persist_env_values(tmp_path / "new" / ".env", {"ANIWORLD_A": "1"})
    assert stat.S_IMODE((tmp_path / "new" / ".env").stat().st_mode) == 0o600
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_concurrent_thread_writers_lose_nothing(tmp_path, template):
    env = tmp_path / ".env"
    merge_env(template, env)
    errors = []

    def writer(number):
        try:
            for round_ in range(10):
                persist_env_values(env, {f"KEY_{number}": str(round_)})
                if number % 3 == 0:
                    merge_env(template, env)
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    from dotenv import dotenv_values

    values = dotenv_values(env)
    assert {f"KEY_{n}" for n in range(8)} <= set(values)
    assert all(values[f"KEY_{n}"] == "9" for n in range(8))
    assert values["ANIWORLD_B"] == "2"


def _process_writer(env, number):
    for round_ in range(10):
        persist_env_values(Path(env), {f"PROC_{number}": str(round_)})


@pytest.mark.skipif(os.name == "nt", reason="fork start method")
def test_concurrent_process_writers_lose_nothing(tmp_path):
    import multiprocessing

    env = tmp_path / ".env"
    env.write_text("ANIWORLD_KEEP=1\n")
    context = multiprocessing.get_context("fork")
    workers = [
        context.Process(target=_process_writer, args=(str(env), n)) for n in range(6)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
        assert worker.exitcode == 0
    from dotenv import dotenv_values

    values = dotenv_values(env)
    assert values["ANIWORLD_KEEP"] == "1"
    assert all(values[f"PROC_{n}"] == "9" for n in range(6))


# ---------------------------------------------------------------------------
# 1.3 every URL is processed without --no-menu
# ---------------------------------------------------------------------------
def test_all_urls_are_processed_without_no_menu(monkeypatch):
    built = []

    def build(url):
        built.append(url)
        return SimpleNamespace(download=Mock())

    monkeypatch.setattr(entry, "model_for_url", build)
    urls = [SEASON + "/episode-1", SEASON + "/episode-2", SEASON + "/episode-3"]
    assert run_cli(monkeypatch, *urls) == 0
    assert built == urls


# ---------------------------------------------------------------------------
# 1.4 failed episodes: exit 1, no traceback, summary only once
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("no_menu", [True, False])
def test_failed_episodes_exit_1_with_one_summary(monkeypatch, capsys, no_menu):
    season = Season([Episode(1), Episode(2, fail=ValueError("no stream"))])
    monkeypatch.setattr(entry, "model_for_url", lambda url: season)
    argv = (["--no-menu"] if no_menu else []) + [SEASON]
    assert run_cli(monkeypatch, *argv) == 1
    out, err = capsys.readouterr()
    assert out.count("failed:") == 1
    assert "S01E02: no stream" in out
    assert "Traceback" not in out + err
    assert "unexpected error" not in (out + err).lower()


def test_run_action_raises_episodes_failed():
    season = Season([Episode(1, fail=RuntimeError("dead link"))])
    with pytest.raises(EpisodesFailed, match="1 episode"):
        entry.run_action(season, "download")


def test_batch_lists_urls_whose_episodes_failed(capsys):
    def run(url):
        if url == "b":
            raise EpisodesFailed([("S01E01", ValueError("x"))])

    failures = run_batch(["a", "b"], "download", run, str)
    assert [name for name, _ in failures] == ["b"]
    assert "Downloaded 1 of 2" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 1.5 --no-menu without URL is a usage error
# ---------------------------------------------------------------------------
def test_no_menu_without_url_is_a_usage_error(monkeypatch, capsys):
    assert run_cli(monkeypatch, "--no-menu") == 2
    err = capsys.readouterr().err
    assert "needs at least one URL" in err
    assert "Traceback" not in err


def test_no_menu_setting_without_url_is_a_usage_error(monkeypatch, capsys):
    monkeypatch.setenv("ANIWORLD_NO_MENU", "1")
    assert run_cli(monkeypatch) == 2
    assert "ANIWORLD_NO_MENU" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 1.6 menu: q / Ctrl-C cancel, empty selection is reported
# ---------------------------------------------------------------------------
def test_quit_keys_cancel_instead_of_confirming():
    form = SimpleNamespace(cancelled=False, exit_editing=Mock())
    menu.QuitForm.cancel_editing(form)
    assert form.cancelled is True
    form.exit_editing.assert_called_once()


def _menu_data():
    return menu.MenuData(
        provider_name="AniWorld",
        series_title="Example",
        episode_urls=[EPISODE],
        episode_labels=["Example - Season 1 - Episode 1"],
        languages=["German Dub", "German Sub"],
        providers=["VOE"],
    )


@pytest.fixture
def fake_form(monkeypatch):
    widgets = {}

    def add(widget_type, **kwargs):
        widget = SimpleNamespace(**kwargs, hidden=False)
        widget.values = kwargs.get("values", [])
        widget.value = kwargs.get("value", [])
        widget.get_selected_objects = lambda: [widget.values[i] for i in widget.value]
        widgets[kwargs["name"]] = widget
        return widget

    form = SimpleNamespace(
        add=add,
        display=Mock(),
        edit=Mock(),
        add_handlers=Mock(),
        resize=Mock(),
        cancelled=False,
    )
    monkeypatch.setattr(menu, "QuitForm", lambda **kwargs: form)
    monkeypatch.setattr(menu.npyscreen, "setTheme", lambda theme: None)
    return form, widgets


def test_cancelled_menu_returns_nothing(fake_form):
    form, _widgets = fake_form
    form.cancelled = True
    app = menu.MenuApp(SERIES, data=_menu_data())
    app.main()
    assert app.result is None


@pytest.mark.parametrize(
    "selection, code, text",
    [(None, 130, "Cancelled"), ([], 130, "No episodes selected")],
)
def test_menu_cancel_and_empty_selection_exit_130(
    monkeypatch, capsys, selection, code, text
):
    result = None
    if selection is not None:
        result = {"action": "Download", "episodes": selection}
    monkeypatch.setattr(menu, "app", Mock(return_value=result))
    assert run_cli(monkeypatch, SERIES) == code
    captured = capsys.readouterr()
    assert text in captured.out + captured.err


# ---------------------------------------------------------------------------
# 1.7 CLI flags reach the menu path
# ---------------------------------------------------------------------------
def test_menu_preselects_cli_action_and_aniskip(fake_form):
    _form, widgets = fake_form
    app = menu.MenuApp(SERIES, data=_menu_data(), default_action="Watch", aniskip=True)
    app.main()
    assert widgets["Action"].get_selected_objects() == ["Watch"]
    assert app.result["action"] == "Watch"
    assert app.result["aniskip"] is True


def test_entry_passes_action_and_aniskip_to_menu(monkeypatch):
    show = Mock(return_value=None)
    monkeypatch.setattr(menu, "app", show)
    run_cli(monkeypatch, "-a", "watch", "--aniskip", SERIES)
    assert show.call_args.kwargs["default_action"] == "Watch"
    assert show.call_args.kwargs["aniskip"] is True


def test_syncplay_options_apply_without_explicit_syncplay_action(monkeypatch):
    monkeypatch.setattr(menu, "app", Mock(return_value=None))
    run_cli(monkeypatch, "--syncplay-host", "sync.example:8999", SERIES)
    assert os.environ["ANIWORLD_SYNCPLAY_HOST"] == "sync.example:8999"


# ---------------------------------------------------------------------------
# 1.8 --version is first and offline; --check-update asks GitHub releases
# ---------------------------------------------------------------------------
def test_version_is_offline_and_wins_over_other_arguments(monkeypatch, capsys):
    monkeypatch.setattr(
        appinfo, "fetch_latest_release", Mock(side_effect=AssertionError)
    )
    assert entry.aniworld(["--anime4k", "Remove", "--version"]) == 0
    assert f"v.{appinfo.VERSION}" in capsys.readouterr().out


@pytest.mark.parametrize(
    "installed, latest, expected, code",
    [
        ("5.8.4+local46", "5.8.4", "latest release", 0),
        ("5.8.4+local46", "v5.9.0", "Update available: v.5.9.0", 1),
        ("5.9.0", "5.8.4", "latest release", 0),
    ],
)
def test_check_update_ignores_the_local_suffix(
    monkeypatch, capsys, installed, latest, expected, code
):
    monkeypatch.setattr(appinfo, "VERSION", installed)
    monkeypatch.setattr(
        appinfo,
        "fetch_latest_release",
        lambda timeout=5: (appinfo.public_version(latest), appinfo.RELEASES_PAGE),
    )
    assert entry.aniworld(["--check-update"]) == code
    assert expected in capsys.readouterr().out


def test_check_update_asks_this_projects_releases():
    assert "darksoon/AniWorld-Downloader-Plus" in appinfo.RELEASES_API
    from aniworld_plus import config

    assert config.PROJECT_REPO == "darksoon/AniWorld-Downloader-Plus"


def test_check_update_failure_is_exit_3(monkeypatch, capsys):
    def fail(timeout=5):
        raise OSError("offline")

    monkeypatch.setattr(appinfo, "fetch_latest_release", fail)
    assert entry.aniworld(["--check-update"]) == 3
    assert "Could not check for updates: offline" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 1.9 episode files: comments, BOM, empty files
# ---------------------------------------------------------------------------
def test_episode_file_skips_comments_and_reads_bom(monkeypatch, tmp_path):
    episode_file = tmp_path / "list.txt"
    episode_file.write_bytes(
        "﻿# my list\n\n  https://a.example/1  \n   # later\nhttps://a.example/2#x\n".encode()
    )
    built = []
    monkeypatch.setattr(
        entry,
        "model_for_url",
        lambda url: built.append(url) or SimpleNamespace(download=Mock()),
    )
    assert run_cli(monkeypatch, "--episode-file", str(episode_file)) == 0
    assert built == ["https://a.example/1", "https://a.example/2#x"]


@pytest.mark.parametrize("content", [b"", b"# only a comment\n\n"])
def test_empty_episode_file_is_an_error_not_a_search(
    monkeypatch, tmp_path, capsys, content
):
    episode_file = tmp_path / "list.txt"
    episode_file.write_bytes(content)
    monkeypatch.setattr(search, "search", Mock(side_effect=AssertionError))
    assert run_cli(monkeypatch, "--episode-file", str(episode_file)) == 2
    assert "contains no URLs" in capsys.readouterr().err


def test_missing_episode_file_is_a_usage_error(monkeypatch, tmp_path, capsys):
    assert run_cli(monkeypatch, "-f", str(tmp_path / "nope.txt")) == 2
    assert "not found" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 1.10 --provider-url never overwrites and never asks
# ---------------------------------------------------------------------------
def test_provider_url_picks_a_free_name_and_never_prompts(monkeypatch, downloads):
    import ffmpeg

    from aniworld_plus.extractors import provider_functions

    (downloads / "input.mkv").write_bytes(b"old")
    monkeypatch.setitem(
        provider_functions, "get_direct_link_from_voe", lambda url: "https://m/v.mp4"
    )
    commands = []
    monkeypatch.setattr(
        ffmpeg.nodes.OutputStream,
        "run",
        lambda stream: commands.append(ffmpeg.compile(stream)),
    )
    code = run_cli(
        monkeypatch, "--provider", "voe", "--provider-url", "https://voe.sx/e/x"
    )
    assert code == 0
    [command] = commands
    assert str(downloads / "input-2.mkv") in command
    assert "-n" in command and "-y" not in command
    assert (downloads / "input.mkv").read_bytes() == b"old"


# ---------------------------------------------------------------------------
# 1.11 search: network errors are messages, the result list can be cancelled
# ---------------------------------------------------------------------------
def test_search_network_error_is_a_message_and_asks_again(monkeypatch, capsys):
    answers = iter(["naruto", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(search, "display_ascii_art", lambda: None)
    monkeypatch.setattr(search, "query", Mock(side_effect=ConnectionError("down")))
    with pytest.raises(OperationCancelled):
        search.search(is_aniworld=True)
    err = capsys.readouterr().err
    assert "Search on aniworld.to failed: down" in err
    assert "Traceback" not in err


class FakeScreen:
    def __init__(self, keys):
        self.keys = list(keys)

    def getmaxyx(self):
        return (10, 40)

    def getch(self):
        return self.keys.pop(0)

    def clear(self):
        pass

    def refresh(self):
        pass

    def addstr(self, *args):
        pass


@pytest.mark.parametrize("key", [ord("q"), 27])
def test_result_list_can_be_cancelled(monkeypatch, key):
    import curses

    for name in ("curs_set", "start_color", "init_pair"):
        monkeypatch.setattr(curses, name, lambda *a: None)
    monkeypatch.setattr(curses, "color_pair", lambda n: 0)
    options = [{"title": "A"}, {"title": "B"}]
    assert search._curses_menu(FakeScreen([key]), options) is None
    assert search._curses_menu(FakeScreen([curses.KEY_DOWN, 10]), options) == options[1]


def test_cancelled_search_exits_130(monkeypatch):
    monkeypatch.setattr(search, "search", Mock(side_effect=OperationCancelled()))
    assert run_cli(monkeypatch) == 130


# ---------------------------------------------------------------------------
# 1.12 menu data: no IndexError, languages from every season
# ---------------------------------------------------------------------------
def _provider_for(series):
    return SimpleNamespace(name="AniWorld", series_cls=lambda url: series)


def test_series_without_episodes_is_a_clear_error():
    series = SimpleNamespace(title="Empty", seasons=[SimpleNamespace(episodes=[])])
    with pytest.raises(menu.MenuError, match="No episodes found"):
        menu.load_menu_data(SERIES, _provider_for(series))
    with pytest.raises(menu.MenuError):
        menu.load_menu_data(
            SERIES, _provider_for(SimpleNamespace(title="None", seasons=[]))
        )


def test_menu_languages_and_hosters_come_from_every_season():
    from aniworld_plus.config import Audio, Subtitles

    def episode(n, data):
        return SimpleNamespace(
            url=f"{SERIES}/e{n}", episode_number=n, provider_data=data
        )

    first = episode(1, {(Audio.JAPANESE, Subtitles.GERMAN): {"VOE": "x"}})
    second = episode(2, {(Audio.GERMAN, Subtitles.NONE): {"Vidoza": "y"}})
    series = SimpleNamespace(
        title="Example",
        seasons=[
            SimpleNamespace(season_number=1, episodes=[first]),
            SimpleNamespace(season_number=2, episodes=[second]),
        ],
    )
    data = menu.load_menu_data(SERIES, _provider_for(series))
    assert data.languages == ["German Sub", "German Dub"]
    assert data.providers == ["VOE", "Vidoza"]
    assert len(data.episode_urls) == 2


def test_menu_error_exits_1_without_traceback(monkeypatch, capsys):
    monkeypatch.setattr(
        menu, "app", Mock(side_effect=menu.MenuError("No episodes found for x"))
    )
    assert run_cli(monkeypatch, SERIES) == 1
    err = capsys.readouterr().err
    assert "Error: No episodes found for x" in err
    assert "Traceback" not in err


# ---------------------------------------------------------------------------
# Usability
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv, attr, expected",
    [
        (["-a", "download"], "action", "Download"),
        (["-a", "WATCH"], "action", "Watch"),
        (["-a", "sync"], "action", "Syncplay"),
        (["-l", "de"], "language", "German Dub"),
        (["-l", "ger-dub"], "language", "German Dub"),
        (["-l", "german dub"], "language", "German Dub"),
        (["-l", "ger-sub"], "language", "German Sub"),
        (["-l", "en-sub"], "language", "English Sub"),
        (["-l", "EN_DUB"], "language", "English Dub"),
        (["-p", "voe"], "provider", "VOE"),
        (["-A", "high"], "anime4k", "High"),
    ],
)
def test_choices_are_case_insensitive_with_aliases(argv, attr, expected):
    assert getattr(arguments.parse_cli(argv), attr) == expected


@pytest.mark.parametrize(
    "argv",
    [
        ["-l", "klingon"],
        ["-a", "explode"],
        ["--web-port", "99999"],
        ["--web-port", "0"],
        ["--no-men", SERIES],  # no abbreviations
        ["--quiet", "--verbose"],
        ["--dry-run", "-a", "watch", SERIES],
    ],
)
def test_usage_errors_exit_2(monkeypatch, argv):
    assert run_cli(monkeypatch, *argv) == 2


def test_legacy_short_options_still_work():
    args = arguments.parse_cli(["-nm", "-sto", "-wP", "8123", "-wFS", SERIES])
    assert (args.no_menu, args.use_sto_search, args.web_port, args.web_force_sso) == (
        True,
        True,
        8123,
        True,
    )


def test_help_texts_are_fixed():
    text = arguments.build_parser().format_help()
    assert "FOLDER" in text and "Output file path" not in text
    for site in ("aniworld.to", "serienstream.to", "hanime.tv", "mangafire.to"):
        assert site in text
    assert "upscaling" not in text
    assert "--no-menu, -nm" in text


@pytest.mark.parametrize(
    "argv, fragment",
    [
        (["--web-port", "8100", SERIES], "--web-port"),
        (["--no-browser", SERIES], "--no-browser"),
        (["-a", "download", "--syncplay-room", "r", SERIES], "--syncplay-room"),
        (["--no-menu", "--keep-watching", SERIES], "--keep-watching"),
        (["-a", "watch", "-o", "x", SERIES], "--output"),
        (["--random-anime", SERIES], "--random-anime"),
    ],
)
def test_ineffective_flags_are_warned_about(argv, fragment):
    warnings = arguments.ineffective_flag_warnings(arguments.parse_cli(argv))
    assert any(fragment in warning for warning in warnings)


def test_no_warnings_for_a_plain_command():
    args = arguments.parse_cli(["-a", "watch", "--aniskip", SERIES])
    assert arguments.ineffective_flag_warnings(args) == []


@pytest.mark.parametrize("argv", [[], [SERIES]])
def test_interactive_use_without_a_terminal_is_explained(monkeypatch, capsys, argv):
    monkeypatch.setattr(entry, "is_interactive", lambda: False)
    monkeypatch.setattr(search, "search", Mock(side_effect=AssertionError))
    monkeypatch.setattr(menu, "app", Mock(side_effect=AssertionError))
    assert run_cli(monkeypatch, *argv) == 2
    err = capsys.readouterr().err
    assert "needs an interactive terminal" in err
    assert "--no-menu" in err


def test_unexpected_error_is_one_line_with_log_path(monkeypatch, capsys):
    def boom(url, action, args):
        raise KeyError("surprise")

    monkeypatch.setattr(entry, "run_interactive_url", boom)
    assert run_cli(monkeypatch, SERIES) == 1
    err = capsys.readouterr().err
    assert "Unexpected error" in err
    assert str(app_logger.log_file_path()) in err
    assert "Traceback" not in err


def test_debug_shows_the_traceback(monkeypatch, capsys):
    def boom(url, action, args):
        raise KeyError("surprise")

    monkeypatch.setattr(entry, "run_interactive_url", boom)
    monkeypatch.setattr("logging.Logger.setLevel", lambda *_: None)
    assert run_cli(monkeypatch, "--debug", SERIES) == 1
    assert "Traceback" in capsys.readouterr().err


def test_network_errors_are_named(monkeypatch, capsys):
    def offline(url, action, args):
        raise ConnectionError("no route")

    monkeypatch.setattr(entry, "run_interactive_url", offline)
    assert run_cli(monkeypatch, SERIES) == 1
    assert "Network problem: no route" in capsys.readouterr().err


def test_ctrl_c_exits_130(monkeypatch):
    def interrupt(url, action, args):
        raise KeyboardInterrupt

    monkeypatch.setattr(entry, "run_interactive_url", interrupt)
    assert run_cli(monkeypatch, SERIES) == 130


def test_dry_run_lists_episodes_without_downloading(monkeypatch, capsys, tmp_path):
    present = tmp_path / "e1.mkv"
    present.write_bytes(b"x")
    episodes = [Episode(1, path=present), Episode(2, path=tmp_path / "e2.mkv")]
    season = Season(episodes)
    monkeypatch.setattr(entry, "model_for_url", lambda url: season)
    assert run_cli(monkeypatch, "--no-menu", "--dry-run", SEASON) == 0
    out = capsys.readouterr().out
    assert f"S01E01  exists    {present}" in out
    assert f"S01E02  download  {tmp_path / 'e2.mkv'}" in out
    assert "1 to download, 1 already present" in out
    assert all(not episode.ran for episode in episodes)


def test_quiet_hides_warnings_but_keeps_errors(monkeypatch, capsys):
    monkeypatch.setattr(entry, "model_for_url", Mock(side_effect=ValueError("bad")))
    code = run_cli(monkeypatch, "--quiet", "--no-menu", "--web-port", "8100", SEASON)
    assert code == 1
    out, err = capsys.readouterr()
    assert "Warning" not in err
    assert "failed" in out


def test_verbose_shows_detail_lines(capsys):
    console_messages.set_verbosity(verbose=True)
    console_messages.detail("more")
    console_messages.set_verbosity()
    console_messages.detail("hidden")
    assert capsys.readouterr().out == "more\n"


def test_no_color_and_non_tty_disable_colours(monkeypatch):
    tty = SimpleNamespace(isatty=lambda: True)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
    assert console_messages.color_enabled(tty) is True
    assert (
        console_messages.color_enabled(SimpleNamespace(isatty=lambda: False)) is False
    )
    monkeypatch.setenv("NO_COLOR", "1")
    assert console_messages.color_enabled(tty) is False


def test_unsupported_url_is_a_clear_error(monkeypatch, capsys):
    assert run_cli(monkeypatch, "https://example.invalid/watch/1") == 1
    err = capsys.readouterr().err
    assert "Unsupported URL" in err
    assert "Supported sites: aniworld.to" in err
    assert "Unexpected" not in err
