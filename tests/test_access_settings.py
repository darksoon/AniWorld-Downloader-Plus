"""Login, requests and Jellyfin sign-in can be switched on the settings page."""

import os

import pytest

from aniworld_plus.web import auth, settings_store
from aniworld_plus.web import requests as download_requests


def test_the_switches_work_right_away(client):
    body = {
        "requests_enabled": False,
        "request_limit": "5",
        "jellyfin_url": "http://jellyfin:8096/",
        "jellyfin_admins": False,
    }
    assert client.put("/api/settings", json=body).status_code == 200
    assert not download_requests.enabled()
    assert download_requests.weekly_limit() == 5
    assert auth.jellyfin_url() == "http://jellyfin:8096"
    seen = client.get("/api/settings").get_json()
    assert seen["request_limit"] == 5 and seen["jellyfin_admins"] is False
    assert client.put("/api/settings", json={"jellyfin_url": ""}).status_code == 200
    assert auth.jellyfin_url() is None


def test_the_login_switch_is_stored_for_the_next_start(client):
    assert client.put("/api/settings", json={"web_auth": True}).status_code == 200
    assert os.environ["ANIWORLD_WEB_AUTH"] == "1"
    # the running app is not changed half way
    assert client.get("/api/queue").status_code == 200
    assert "ANIWORLD_WEB_AUTH=1" in settings_store.export_env()


@pytest.mark.parametrize(
    "body",
    [
        {"request_limit": "-1"},
        {"request_limit": "x"},
        {"request_limit": 5000},
        {"jellyfin_url": "jellyfin:8096"},
        {"jellyfin_url": "file:///etc/passwd"},
        {"jellyfin_url": "http://user:pw@jellyfin:8096"},
        {"jellyfin_url": "http://"},
    ],
)
def test_bad_values_are_refused(client, body):
    assert client.put("/api/settings", json=body).status_code == 400


def test_the_page_offers_the_switches(client):
    page = client.get("/settings").get_data(as_text=True)
    for field in ("web_auth", "requests_enabled", "jellyfin_admins"):
        assert f'data-setting="{field}"' in page
    assert 'id="jellyfinUrl"' in page and 'id="requestLimit"' in page
