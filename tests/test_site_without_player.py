"""A site that shows a page of its own instead of the player."""

import json
from types import SimpleNamespace

import pytest

from aniworld_plus.models.burningseries.series import BurningSeriesVPNWarning
from aniworld_plus.models.common.common import ProviderUnavailable
from aniworld_plus.web import db, error_explain, worker

EPS = [f"https://bs.cine.to/serie/X/1/{i}-A/de" for i in range(1, 9)]
ADVERT = (
    "Download failed for all providers. VOE: BurningSeries returned a VPN warning "
    "page instead of a player; no usable stream mirror was found."
)


@pytest.fixture
def run(client, monkeypatch):
    monkeypatch.setattr(worker, "_RETRY_PAUSE", 0)
    monkeypatch.setattr(worker.disk_guard, "check", lambda path: None)

    def go(answers):
        tried = []

        def build(url, *rest):
            def download():
                tried.append(url)
                if answers(url):
                    raise RuntimeError(answers(url))

            return SimpleNamespace(name="BurningSeries"), SimpleNamespace(
                selected_provider="VOE", download=download
            )

        monkeypatch.setattr(worker, "_build_episode", build)
        qid = db.add_to_queue(
            "X", "https://bs.cine.to/serie/X", EPS, "German Dub", "VOE"
        )
        status = worker._process(db.get_queue_item(qid))
        return status, tried, json.loads(db.get_queue_item(qid)["errors"] or "[]")

    return go


def test_three_adverts_in_a_row_end_the_item(run):
    status, tried, errors = run(lambda url: ADVERT)
    assert status == "failed"
    assert tried == EPS[:3], "the others and a second try are pointless"
    assert [e["url"] for e in errors] == EPS, "every episode can be loaded later"


def test_what_was_loaded_before_counts(run):
    status, tried, errors = run(lambda url: None if url in EPS[:2] else ADVERT)
    assert status == "completed"
    assert tried == EPS[:5]
    assert [e["url"] for e in errors] == EPS[2:]


def test_another_error_does_not_end_it(run):
    status, tried, _ = run(lambda url: "dead" if url == EPS[1] else None)
    assert status == "completed"
    assert tried == [*EPS, EPS[1]]


def test_the_advert_is_not_asked_for_again():
    assert issubclass(BurningSeriesVPNWarning, ProviderUnavailable)


@pytest.mark.parametrize(
    ("text", "cause"),
    [
        (ADVERT, "site_no_video"),
        ("VOE: Provider 'VOE' unavailable for https://a.test/x", "hoster_dead"),
        (
            "VOE: Language 'German Dub' with provider 'VOE' is not available for x",
            "language_missing",
        ),
    ],
)
def test_the_queue_names_the_reason(text, cause):
    assert error_explain.classify(text) == cause
