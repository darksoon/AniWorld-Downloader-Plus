"""A second click must not queue the same episodes again."""

from aniworld_plus.web import db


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


def test_other_language_or_library_is_a_new_copy(client):
    ep = "https://s.to/serie/x/staffel-1/episode-1"
    _post(client, [ep])
    res = client.post(
        "/api/download",
        json={
            "episodes": [ep],
            "title": "X",
            "series_url": "https://s.to/serie/x",
            "language": "English Dub",
        },
    )
    assert res.status_code == 200


def test_trailing_slash_does_not_bypass(client):
    ep = "https://s.to/serie/x/staffel-1/episode-1"
    _post(client, [ep])
    res = client.post(
        "/api/download",
        json={
            "episodes": [ep + "/"],
            "title": "X",
            "series_url": "https://s.to/serie/x/",
        },
    )
    assert res.status_code == 409


def test_bad_episode_entries_are_400(client):
    res = client.post(
        "/api/download",
        json={
            "episodes": [["nested"]],
            "title": "X",
            "series_url": "https://s.to/serie/x",
        },
    )
    assert res.status_code == 400


def test_resume_requeues_only_failed_episodes(client):
    import json

    eps = [f"https://s.to/serie/x/staffel-1/episode-{i}" for i in (1, 2, 3)]
    qid = _post(client, eps).get_json()["queue_id"]
    db.update_queue_errors(qid, [{"url": eps[1], "error": "boom"}])
    db.set_queue_status(qid, "completed")
    res = client.post(f"/api/queue/{qid}/resume")
    assert res.status_code == 200 and res.get_json()["queued"] == 1
    item = db.get_queue_item(qid)
    assert item["status"] == "queued" and json.loads(item["episodes"]) == [eps[1]]
    assert client.post(f"/api/queue/{qid}/resume").status_code == 400


def test_partial_item_counts_as_needing_attention(client):
    eps = [f"https://s.to/serie/y/staffel-1/episode-{i}" for i in (1, 2)]
    qid = client.post(
        "/api/download",
        json={"episodes": eps, "title": "Y", "series_url": "https://s.to/serie/y"},
    ).get_json()["queue_id"]
    db.update_queue_errors(qid, [{"url": eps[0], "error": "x"}])
    db.set_queue_status(qid, "completed")
    counts = db.queue_counts()
    assert counts["failed"] == 1 and counts["completed"] == 0
    items, total = db.get_queue_page(status="failed")
    assert total == 1 and items[0]["id"] == qid


def test_resume_on_failed_item_requeues_everything(client):
    import json

    eps = [f"https://s.to/serie/z/staffel-1/episode-{i}" for i in (1, 2, 3)]
    qid = client.post(
        "/api/download",
        json={"episodes": eps, "title": "Z", "series_url": "https://s.to/serie/z"},
    ).get_json()["queue_id"]
    db.update_queue_errors(qid, [{"url": "", "error": "disk full"}])
    db.set_queue_status(qid, "failed")
    assert client.post(f"/api/queue/{qid}/resume").get_json()["queued"] == 3
    assert json.loads(db.get_queue_item(qid)["episodes"]) == eps


def test_resume_refused_while_worker_inside(client, monkeypatch):
    from aniworld_plus.web import worker

    qid = _post(client, ["https://s.to/serie/x/staffel-1/episode-9"]).get_json()[
        "queue_id"
    ]
    db.set_queue_status(qid, "cancelled")
    monkeypatch.setattr(worker, "current_item_id", qid)
    assert client.post(f"/api/queue/{qid}/resume").status_code == 409
    assert client.post(f"/api/queue/{qid}/retry").status_code == 409
