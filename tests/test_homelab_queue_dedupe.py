"""A second click must not queue the same episodes again."""

from aniworld.web import db


def _post(client, eps):
    return client.post(
        "/api/download",
        json={"episodes": eps, "title": "X", "series_url": "https://s.to/serie/x"},
        headers={"Sec-Fetch-Site": "same-origin"},
    )


def test_second_click_is_rejected(client):
    eps = [
        "https://s.to/serie/x/staffel-1/episode-1",
        "https://s.to/serie/x/staffel-1/episode-2",
    ]
    first = _post(client, eps)
    assert first.status_code == 200
    assert first.get_json()["queued"] == 2
    second = _post(client, eps)
    assert second.status_code == 409
    assert second.get_json()["error"] == "already_queued"


def test_only_new_episodes_are_added(client):
    _post(client, ["https://s.to/serie/x/staffel-1/episode-1"])
    res = _post(
        client,
        [
            "https://s.to/serie/x/staffel-1/episode-1",
            "https://s.to/serie/x/staffel-1/episode-2",
        ],
    )
    data = res.get_json()
    assert res.status_code == 200
    assert data["queued"] == 1 and data["skipped"] == 1


def test_finished_items_do_not_block(client):
    qid = _post(client, ["https://s.to/serie/x/staffel-1/episode-1"]).get_json()[
        "queue_id"
    ]
    db.set_queue_status(qid, "completed")
    assert (
        _post(client, ["https://s.to/serie/x/staffel-1/episode-1"]).status_code == 200
    )
