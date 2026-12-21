"""Host header allowlist against DNS rebinding."""

import pytest

from aniworld_plus.web import hostcheck


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("ANIWORLD_WEB_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("ANIWORLD_WEB_BASE_URL", raising=False)


@pytest.mark.parametrize(
    "host",
    [
        "mediabox.lan",
        "mediabox.lan:80",
        "ANIWORLD.LAN.",
        "192.168.1.10:8080",
        "192.168.1.10",
        "127.0.0.1:8080",
        "[::1]:8080",
        "[fe80::1%25eth0]:8080",
        "localhost",
        "localhost:8080",
        "nas",
        "media.home.arpa",
        "box.local",
        "app.internal:8443",
    ],
)
def test_local_names_and_addresses_are_allowed(host):
    assert hostcheck.host_allowed(host)


@pytest.mark.parametrize(
    "host",
    ["evil.example", "evil.example:8080", "mediabox.lan.evil.example", ""],
)
def test_foreign_names_are_rejected(host):
    assert not hostcheck.host_allowed(host)


def test_the_base_url_host_is_allowed(monkeypatch):
    monkeypatch.setenv("ANIWORLD_WEB_BASE_URL", "https://anime.example.com/")
    assert hostcheck.host_allowed("anime.example.com")
    assert not hostcheck.host_allowed("other.example.com")


def test_configured_hosts_and_wildcards(monkeypatch):
    monkeypatch.setenv("ANIWORLD_WEB_ALLOWED_HOSTS", "dl.example.org, *.example.net")
    assert hostcheck.host_allowed("dl.example.org:443")
    assert hostcheck.host_allowed("a.b.example.net")
    assert hostcheck.host_allowed("example.net")
    assert not hostcheck.host_allowed("badexample.net")
    assert not hostcheck.host_allowed("evil.example")


def test_a_star_turns_the_check_off(monkeypatch):
    monkeypatch.setenv("ANIWORLD_WEB_ALLOWED_HOSTS", "*")
    assert hostcheck.host_allowed("evil.example")


@pytest.mark.parametrize(
    "host",
    ["mediabox.lan", "192.168.1.10:8080", "127.0.0.1:8080", "[::1]:8080"],
)
def test_the_app_answers_for_allowed_hosts(client, host):
    response = client.get("/api/health", headers={"Host": host})
    assert response.status_code != 421


def test_the_app_answers_421_for_a_foreign_host(client):
    response = client.get("/", headers={"Host": "evil.example"})
    assert response.status_code == 421
    response = client.post("/api/queue", json={}, headers={"Host": "evil.example:8080"})
    assert response.status_code == 421


def test_the_check_sees_the_real_host_even_with_a_base_url(monkeypatch, make_app):
    monkeypatch.setenv("ANIWORLD_WEB_BASE_URL", "https://anime.example.com")
    client = make_app().test_client()
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 421
    assert (
        client.get("/api/health", headers={"Host": "anime.example.com"}).status_code
        != 421
    )
