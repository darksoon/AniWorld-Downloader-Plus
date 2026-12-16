"""Homelab: writes from other websites are refused, the own UI works."""


def test_same_origin_write_passes(client):
    response = client.post(
        "/api/library/check/stop", headers={"Sec-Fetch-Site": "same-origin"}
    )
    assert response.status_code != 403


def test_cross_site_write_is_blocked(client):
    response = client.post(
        "/api/library/check/stop", headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert response.status_code == 403


def test_foreign_origin_without_fetch_metadata_is_blocked(client):
    response = client.post(
        "/api/library/check/stop", headers={"Origin": "http://evil.example"}
    )
    assert response.status_code == 403


def test_reads_from_anywhere_still_work(client):
    response = client.get("/api/health", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code in (200, 503)


def test_scripts_without_browser_headers_still_work(client):
    assert client.post("/api/library/check/stop").status_code != 403
