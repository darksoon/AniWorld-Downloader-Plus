"""Findings of the audit of 2026-12-28."""

import json
import logging
import os
from types import SimpleNamespace

import niquests
import pytest

from aniworld_plus import logger
from aniworld_plus.config import Audio, Subtitles
from aniworld_plus.extractors.provider import voe
from aniworld_plus.logger import AppLogFileHandler
from aniworld_plus.models.common import ProviderData, common, http
from aniworld_plus.models.common.http import CaptchaRequired, PlayerVerificationTimeout
from aniworld_plus.playwright import captcha
from aniworld_plus.web import backup, db, history, queue_pause, settings_store, worker

EPISODE = "https://s.to/serie/x/staffel-1/episode-1"


def test_a_backup_brings_no_placeholders():
    raw = (
        b"ANIWORLD_LANGUAGE='German Dub'\nANIWORLD_WEBHOOK_URL='https://x/${SECRET}'\n"
    )
    assert backup._settings(raw) == {"ANIWORLD_LANGUAGE": "'German Dub'"}


def test_the_webhook_body_is_not_exported(monkeypatch):
    monkeypatch.setenv("ANIWORLD_WEBHOOK_BODY", "marker-body")
    assert "marker-body" not in settings_store.export_env()


def test_a_cancel_in_the_pause_starts_no_second_try(client, monkeypatch):
    monkeypatch.setattr(worker, "_RETRY_PAUSE", 5)
    monkeypatch.setattr(worker.disk_guard, "check", lambda path: None)
    qid = db.add_to_queue("X", "https://s.to/serie/x", [EPISODE], "German Dub", "VOE")
    db.set_queue_status(qid, "running")
    tries = []

    class Episode:
        selected_provider = "VOE"

        def download(self):
            tries.append(1)
            raise RuntimeError("dead")

    monkeypatch.setattr(
        worker, "_build_episode", lambda *a: (SimpleNamespace(name="VOE"), Episode())
    )
    monkeypatch.setattr(worker.time, "sleep", lambda seconds: db.cancel_queue_item(qid))
    assert worker._process(db.get_queue_item(qid)) == "cancelled"
    assert len(tries) == 1


def test_an_unsolved_voe_captcha_is_asked_once(monkeypatch):
    asked = []

    def unsolved(url):
        asked.append(url)
        raise PlayerVerificationTimeout("Player verification timed out")

    monkeypatch.setattr(voe, "_voe_get", lambda url, *_: ("", url, 403))
    monkeypatch.setattr(voe, "solve_captcha_page", unsolved)
    with pytest.raises(PlayerVerificationTimeout) as caught:
        voe.get_direct_link_from_voe("https://voe.sx/e/a")
    assert caught.value.hoster_only and len(asked) == 1


def test_the_page_solver_parks_on_a_timeout(monkeypatch):
    seen = {}
    monkeypatch.setattr(captcha, "_solve", lambda url, **kw: seen.update(kw))
    captcha.solve_captcha_page("https://voe.sx/e/a")
    assert seen == {"html": True, "park_on_timeout": True}


def _episode(tmp_path, answers):
    """A film whose hosters answer with these errors, in this order."""
    asked = []

    class Film:
        url = "https://a.test/x"
        selected_language = "German Dub"
        selected_path = str(tmp_path)
        _file_name, _file_extension = "X", "mkv"
        _base_folder = _folder_path = tmp_path / "X"
        _episode_path = tmp_path / "X" / "X.mkv"
        _provider = "VOE"
        provider_data = ProviderData(
            {(Audio.GERMAN, Subtitles.NONE): dict.fromkeys(answers, "https://a.test")}
        )

        @property
        def is_downloaded(self):
            return common.check_downloaded(self._episode_path)

        @property
        def selected_provider(self):
            return self._provider

        @selected_provider.setter
        def selected_provider(self, value):
            self._provider = value

        def provider_attempt_order(self):
            return tuple(answers)

        @property
        def stream_url(self):
            asked.append(self.selected_provider)
            raise answers[self.selected_provider]

    return Film(), asked


@pytest.fixture
def no_ffmpeg_setup(monkeypatch):
    """On Windows a download fetches FFmpeg first."""
    monkeypatch.setattr(common.DependencyManager, "fetch_binary", lambda *a, **k: None)


def _hoster_captcha():
    error = PlayerVerificationTimeout("Player verification timed out")
    error.hoster_only = True
    return error


def test_another_hoster_is_tried_before_the_captcha_counts(
    tmp_path, monkeypatch, no_ffmpeg_setup
):
    monkeypatch.setattr(common.time, "sleep", lambda s: None)
    gone = common.ProviderUnavailable("gone")
    episode, asked = _episode(tmp_path, {"VOE": _hoster_captcha(), "Vidoza": gone})
    with pytest.raises(PlayerVerificationTimeout):
        common.download(episode)
    assert asked[0] == "VOE" and "Vidoza" in asked and asked.count("VOE") == 1


def test_a_captcha_of_the_site_ends_it_at_once(tmp_path, no_ffmpeg_setup):
    site = PlayerVerificationTimeout("Player verification timed out")
    episode, asked = _episode(
        tmp_path, {"VOE": site, "Vidoza": RuntimeError("not reached")}
    )
    with pytest.raises(PlayerVerificationTimeout):
        common.download(episode)
    assert asked == ["VOE"]


@pytest.mark.parametrize(
    ("status", "text", "error"),
    [
        (403, "<title>Just a moment...</title>", CaptchaRequired),
        (503, "<title>Just a moment...</title>", CaptchaRequired),
        (200, "<title>Just a moment...</title>", CaptchaRequired),
        (429, "slow down", niquests.HTTPError),
        (503, "maintenance", niquests.HTTPError),
        (404, "nothing", niquests.HTTPError),
    ],
)
def test_only_a_real_challenge_is_a_captcha(monkeypatch, status, text, error):
    class Answer:
        status_code = status

        def raise_for_status(self):
            if status >= 400:
                raise niquests.HTTPError(f"{status} Client Error")

    Answer.text = text
    monkeypatch.setattr(http.GLOBAL_SESSION, "get", lambda *a, **k: Answer())
    with pytest.raises(error):
        http.get_html("https://a.test/")


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        ("Target not reachable: /mnt/My Films is gone", "Target not reachable: …"),
        ("No space in 'C:\\Users\\a b\\x'", "No space in '…"),
        (
            "HTTP 404 for https://s.to/serie/x 1/2",
            "HTTP 404 for https://s.to/serie/x 1/2",
        ),
        (None, None),
    ],
)
def test_users_see_no_folders_in_the_history(app, monkeypatch, error, shown):
    from aniworld_plus.web.views import api_history

    row = {"path": None, "error": error}
    for admin, expected in ((True, error), (False, shown)):
        monkeypatch.setattr(api_history, "_is_admin", lambda admin=admin: admin)
        monkeypatch.setattr(history, "for_episode", lambda url: [dict(row)])
        with app.test_request_context("/?url=x"):
            item = api_history.history_episode().json["items"][0]
        assert item["error"] == expected


def test_a_name_used_again_owns_no_old_downloads(client):
    db.create_user("boss", "test-passwort", role="admin")
    user = db.create_user("anna", "test-passwort")
    qid = db.add_to_queue("X", "u", [EPISODE], "German Dub", "VOE", username="anna")
    assert db.delete_user(user)[0]
    assert db.get_queue_item(qid)["username"] is None


def test_a_window_without_length_is_no_window(monkeypatch, tmp_path):
    file = tmp_path / "pause.json"
    file.write_text(json.dumps({"window": "10:00-10:00"}))
    monkeypatch.setattr(queue_pause, "_path", lambda: file)
    assert queue_pause._load()["window"] == ""


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")
def test_the_log_is_private(tmp_path):
    file = tmp_path / "a.log"
    file.write_text("old\n")
    file.chmod(0o664)
    handler = AppLogFileHandler(str(file))
    handler.emit(logging.LogRecord("x", logging.INFO, "", 0, "hi", (), None))
    handler.close()
    assert file.stat().st_mode & 0o777 == 0o600
    assert file.read_text() == "old\nhi\n"


def test_a_click_into_a_changing_page_is_dropped():
    def lost(*args, **kwargs):
        raise captcha.Error("navigating")

    session = captcha.CaptchaSession()
    session.enqueue_click(1, 2)
    session.update(SimpleNamespace(mouse=SimpleNamespace(click=lost), screenshot=lost))
    assert session.clicks.empty()


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")
def test_the_log_follows_no_link_in_a_shared_folder(tmp_path, monkeypatch):
    victim = tmp_path / "victim"
    victim.write_text("mine")
    victim.chmod(0o644)
    link = tmp_path / "shared.log"
    link.symlink_to(victim)
    monkeypatch.setattr(logger, "_fallback_log_path", lambda name: link)
    handler = AppLogFileHandler(str(victim / "no" / "a.log"))
    handler.emit(logging.LogRecord("x", logging.INFO, "", 0, "hi", (), None))
    handler.close()
    assert victim.read_text() == "mine"
    assert victim.stat().st_mode & 0o777 == 0o644
