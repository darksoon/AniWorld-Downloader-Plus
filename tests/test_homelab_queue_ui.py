"""Homelab queue page: errors explained, failures grouped above finished rows."""

from aniworld.web import db, error_explain


def test_a_captcha_error_is_explained_as_captcha():
    raw = "Player verification timed out for https://x. Retry and complete verification in the queue's CAPTCHA viewer."
    assert error_explain.classify(raw) == "captcha"


def test_an_unmatched_error_stays_unknown():
    assert error_explain.classify("something odd happened") == "unknown"


def test_the_word_language_alone_is_not_a_language_problem():
    assert error_explain.classify("bad language header") == "unknown"


def test_the_paged_queue_carries_an_error_summary(client, queue_item):
    queue_id = queue_item("Unicorn Academy")
    db.update_queue_errors(
        queue_id, [{"url": "u", "error": "Connection reset by peer"}]
    )
    db.set_queue_status(queue_id, "failed")
    item = client.get("/api/queue?limit=25").get_json()["items"][0]
    assert item["error_summary"]["causes"][0]["cause"] == "connection"
    assert item["error_summary"]["retryable"] is True


def test_a_row_without_errors_has_no_summary(client, queue_item):
    queue_item("Naruto")
    item = client.get("/api/queue?limit=25").get_json()["items"][0]
    assert item["error_summary"] is None


def test_failed_rows_sort_above_finished_ones(client, queue_item):
    done = queue_item("Done")
    failed = queue_item("Failed")
    db.set_queue_status(done, "completed")
    db.set_queue_status(failed, "failed")
    titles = [i["title"] for i in client.get("/api/queue?limit=25").get_json()["items"]]
    assert titles.index("Failed") < titles.index("Done")
