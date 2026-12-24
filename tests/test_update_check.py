"""The notice about a new version next to the version number."""

import re
from pathlib import Path

import pytest

from aniworld_plus.web import settings_store, update_check
from aniworld_plus.web.views import ADMIN_ENDPOINTS

STATIC = Path(settings_store.__file__).parent / "static"
BODY = """
### 🇩🇪 Deutsch

**Neu**

- Etwas

### 🇬🇧 English

- Something

**Full Changelog**: https://example.test
"""


def release(tag, **more):
    return {
        "tag_name": tag,
        "body": BODY,
        "published_at": "2026-12-24T10:00:00Z",
        **more,
    }


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(update_check, "_cache", {"until": 0.0, "releases": []})
    monkeypatch.setattr(update_check, "get_version", lambda: "5.9.0")
    monkeypatch.setenv("ANIWORLD_UPDATE_CHECK", "1")


@pytest.fixture
def github(monkeypatch):
    asked = []

    def set_releases(*releases):
        def fetch():
            asked.append(1)
            if releases and isinstance(releases[0], Exception):
                raise releases[0]
            return list(releases)

        monkeypatch.setattr(update_check, "_fetch", fetch)
        return asked

    return set_releases


def test_all_skipped_releases_are_listed_newest_first(client, github):
    github(
        release("v5.9.0"),
        release("v5.9.1"),
        release("v5.10.0"),
        release("v6.0.0", prerelease=True),
        release("v7.0.0", draft=True),
        release("nightly"),
    )
    data = client.get("/api/update").get_json()
    assert data["available"] is True and data["latest"] == "5.10.0"
    assert [r["version"] for r in data["releases"]] == ["5.10.0", "5.9.1"]
    notes = data["releases"][0]["notes"]
    assert notes == {"de": "**Neu**\n\n- Etwas", "en": "- Something"}


@pytest.mark.parametrize("installed", ["5.9.0", "5.9.0+local1", "5.10.0"])
def test_up_to_date_or_ahead_is_no_update(monkeypatch, github, installed):
    monkeypatch.setattr(update_check, "get_version", lambda: installed)
    github(release("v5.9.0"))
    state = update_check.state()
    assert state["available"] is False
    assert len(state["releases"]) == (0 if installed == "5.10.0" else 1)


def test_github_is_asked_once_also_after_a_failure(github):
    asked = github(OSError("offline"))
    assert update_check.state()["latest"] == ""
    update_check.state()
    assert len(asked) == 1
    asked = github(release("v5.10.0"))
    update_check._cache["until"] = 0.0
    update_check.state()
    assert update_check.state()["available"] is True
    assert len(asked) == 2


def test_a_failure_keeps_what_was_known(github):
    github(release("v5.10.0"))
    update_check.state()
    github(OSError("offline"))
    update_check._cache["until"] = 0.0
    assert update_check.state()["available"] is True


def test_switched_off_nobody_is_asked(monkeypatch, github):
    asked = github(release("v5.10.0"))
    monkeypatch.setenv("ANIWORLD_UPDATE_CHECK", "0")
    state = update_check.state()
    assert not asked and state["enabled"] is False and not state["available"]


def test_only_admins_see_it_and_every_text_is_translated(client):
    assert "api.update_state" in ADMIN_ENDPOINTS
    html = client.get("/").get_data(as_text=True)
    assert 'id="appVersionBadge"' in html and "update.js" in html
    js = (STATIC / "update.js").read_text(encoding="utf-8")
    known = (STATIC / "i18n.js").read_text(encoding="utf-8")
    keys = set(re.findall(r'"(update\.[a-z_]+)"', html + js)) - {"update.js"}
    assert len(keys) >= 7
    assert not [key for key in keys if f'"{key}":' not in known]
    # the page itself never talks to GitHub
    common = (STATIC / "common.js").read_text(encoding="utf-8")
    assert "api.github.com" not in js + common
