"""Homelab: ignored episodes leave the missing list and are never queued."""

from aniworld.web import ignored_episodes

URL1 = "https://aniworld.to/anime/stream/naruto/staffel-1/episode-1"
URL2 = "https://aniworld.to/anime/stream/naruto/staffel-1/episode-2"


def test_ignore_and_show_again():
    assert ignored_episodes.split([URL1, URL2]) == ([URL1, URL2], [])
    ignored_episodes.set_ignored([URL2], True)
    assert ignored_episodes.split([URL1, URL2]) == ([URL1], [URL2])
    ignored_episodes.set_ignored([URL2], False)
    assert ignored_episodes.split([URL1, URL2]) == ([URL1, URL2], [])


def test_the_api_stores_the_choice(client):
    response = client.post(
        "/api/library/check/ignore", json={"episodes": [URL1], "ignore": True}
    )
    assert response.status_code == 200
    assert response.get_json()["ignored"] == 1
    assert URL1 in ignored_episodes.load()


def test_the_api_wants_a_list(client):
    response = client.post("/api/library/check/ignore", json={"episodes": "x"})
    assert response.status_code == 400
