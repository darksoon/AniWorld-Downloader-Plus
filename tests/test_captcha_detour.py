"""Another site is asked before a captcha opens."""

from types import SimpleNamespace

import pytest

from aniworld_plus.models.common.common import DownloadCancelled
from aniworld_plus.models.common.http import CaptchaAhead, PlayerVerificationTimeout
from aniworld_plus.playwright import captcha
from aniworld_plus.web import db, mirror, worker

URL = "https://serienstream.to/serie/x/staffel-1/episode-2"


def test_the_browser_stays_closed_only_inside_the_block():
    with (
        pytest.raises(CaptchaAhead),
        captcha.stop_before_captcha(),
        captcha._solving("https://example.com"),
    ):
        pytest.fail("opened")
    assert not captcha._captcha_lock.locked()
    with captcha._solving("https://example.com"):
        pass


class Episode:
    """`needs` is what download() runs into."""

    selected_provider = "VOE"

    def __init__(self, url, needs, log):
        self.url, self.needs, self.log = url, needs, log

    def download(self):
        quiet = getattr(captcha._local, "stop_before", False)
        self.log.append((self.url, quiet))
        if self.needs == "captcha":
            with captcha._solving(self.url):
                raise PlayerVerificationTimeout("Player verification timed out")
        if self.needs:
            raise self.needs


@pytest.fixture
def run(client, monkeypatch):
    monkeypatch.setattr(worker, "_RETRY_PAUSE", 0)
    monkeypatch.setattr(worker.disk_guard, "check", lambda path: None)
    monkeypatch.delenv("ANIWORLD_MIRROR_FALLBACK", raising=False)

    def go(needs, twins, source="manual"):
        log = []
        monkeypatch.setattr(
            worker,
            "_build_episode",
            lambda url, *_: (
                SimpleNamespace(name="SerienStream"),
                Episode(url, needs, log),
            ),
        )
        monkeypatch.setattr(
            mirror,
            "elsewhere",
            lambda episode, build: iter([Episode(u, n, log) for u, n in twins]),
        )
        qid = db.add_to_queue(
            "X", "https://s.to/serie/x", [URL], "German Dub", "VOE", source=source
        )
        return worker._process(db.get_queue_item(qid)), log

    return go


def test_no_captcha_no_detour(run):
    assert run(None, [("a", None)]) == ("completed", [(URL, True)])


def test_the_first_site_without_a_captcha_is_used(run):
    status, log = run("captcha", [("a", "captcha"), ("b", None), ("c", None)])
    assert status == "completed"
    assert log == [(URL, True), ("a", True), ("b", True)]


def test_the_captcha_opens_when_no_site_helps(run):
    status, log = run("captcha", [("a", RuntimeError("dead"))])
    assert status == "parked"
    assert log == [(URL, True), ("a", True), (URL, False)]


def test_a_swap_is_loaded_from_where_it_was_measured(run):
    _, log = run("captcha", [("a", None)], source="upgrade")
    assert log == [(URL, False)]


def test_it_can_be_switched_off(run, monkeypatch):
    monkeypatch.setenv("ANIWORLD_MIRROR_FALLBACK", "0")
    _, log = run("captcha", [("a", None)])
    assert log == [(URL, False)]


def test_a_cancel_ends_the_search(run):
    _, log = run("captcha", [("a", DownloadCancelled("stop")), ("b", None)])
    assert ("b", True) not in log
    assert (URL, False) not in log


class MoflixTwin:
    """Stands in for the page of an episode."""

    def __init__(self, url, hosters=("VOE",)):
        self.url, self.hosters = url, hosters

    def available_providers(self, language):
        return self.hosters


@pytest.fixture
def moflix(monkeypatch):
    monkeypatch.setenv("ANIWORLD_ENABLE_MOFLIX", "1")
    monkeypatch.setattr(mirror, "_cache", {})
    page = "https://moflix-stream.xyz/titles/5"
    monkeypatch.setattr(
        mirror,
        "_search",
        lambda site, title: [
            {"url": page + "0", "imdb_id": "tt9"},
            {"url": page, "imdb_id": "tt1"},
        ],
    )
    listed = [
        SimpleNamespace(episode_number=1, title_de="", title_en="Der Anfang vom Ende"),
        SimpleNamespace(episode_number=2, title_de="", title_en="Die lange Nacht"),
    ]
    monkeypatch.setattr(
        mirror,
        "resolve_provider",
        lambda url: SimpleNamespace(
            season_cls=lambda **_: SimpleNamespace(episodes=listed)
        ),
    )
    return SimpleNamespace(
        url=URL,
        title_de="Die lange Nacht",
        title_en="",
        selected_language="German Dub",
        series=SimpleNamespace(url=URL.split("/staffel")[0], title="X", imdb="tt1"),
        _base_folder="/lib/X",
        _episode_path="/lib/X/X S01E02.mkv",
    )


def test_moflix_needs_the_same_series_and_title(moflix):
    twin = mirror._moflix_episode(moflix, MoflixTwin)
    assert twin.url == "https://moflix-stream.xyz/titles/5/season/1/episodes/2"
    assert twin._MoflixTwin__episode_path == moflix._episode_path
    assert twin._mirror_source_url == URL
    moflix.title_de = "Ganz andere Folge"
    assert mirror._moflix_episode(moflix, MoflixTwin) is None
    moflix.title_de = "Episode 2"  # says nothing, so it confirms nothing
    assert mirror._moflix_episode(moflix, MoflixTwin) is None


def test_moflix_is_left_alone(moflix, monkeypatch):
    assert mirror._moflix_episode(moflix, lambda url: MoflixTwin(url, ())) is None
    moflix.selected_language = "German Sub"
    assert mirror._moflix_episode(moflix, MoflixTwin) is None
    moflix.selected_language = "German Dub"
    monkeypatch.setenv("ANIWORLD_ENABLE_MOFLIX", "0")
    assert mirror._moflix_episode(moflix, MoflixTwin) is None


def test_one_site_in_trouble_does_not_stop_the_next(monkeypatch):
    def broken(original, build):
        raise RuntimeError("down")

    monkeypatch.setattr(mirror, "mirror_episode", broken)
    monkeypatch.setattr(mirror, "_moflix_episode", lambda original, build: "twin")
    broken.__name__ = "mirror_episode"
    assert list(mirror.elsewhere(SimpleNamespace(url=URL), None)) == ["twin"]
