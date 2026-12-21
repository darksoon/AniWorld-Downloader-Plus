"""#22: repairs show up as one item up front, wrongly flagged files can be ignored."""

import json
import os

from aniworld_plus.web import db, ignored_files

SERIES = "https://aniworld.to/anime/stream/repair-show"
E = SERIES + "/staffel-1/episode-{}"


def _item(queue_id):
    return next(item for item in db.get_queue() if item["id"] == queue_id)


def test_repairs_of_one_copy_share_one_item_in_front():
    db.init_db()
    first = db.add_to_queue("Other", "https://x/other", ["a"], "German Dub", "VOE")
    repair = db.add_repair_to_queue(
        "Repair Show", SERIES, [E.format(6)], "German Dub", "VOE", None
    )
    again = db.add_repair_to_queue(
        "Repair Show", SERIES, [E.format(7), E.format(6)], "German Dub", "VOE", None
    )
    assert again == repair
    item = _item(repair)
    assert item["source"] == "repair" and item["total_episodes"] == 2
    episodes = item["episodes"]
    if isinstance(episodes, str):
        episodes = json.loads(episodes)
    assert episodes == [E.format(6), E.format(7)]
    waiting = [i["id"] for i in db.get_queue() if i["status"] == "queued"]
    assert waiting.index(repair) < waiting.index(first)


def test_another_language_gets_its_own_item():
    db.init_db()
    dub = db.add_repair_to_queue("S", SERIES, [E.format(1)], "German Dub", "VOE", None)
    sub = db.add_repair_to_queue("S", SERIES, [E.format(1)], "German Sub", "VOE", None)
    assert dub != sub


def test_ignored_file_counts_until_it_changes(tmp_path):
    folder = tmp_path / "Show"
    (folder / "Season 01").mkdir(parents=True)
    path = folder / "Season 01" / "Show S01E05.mkv"
    path.write_bytes(b"x" * 100)
    problems = [
        {"kind": "broken", "file": "Season 01/Show S01E05.mkv", "reason": "short"}
    ]

    assert ignored_files.split(folder, problems) == (problems, [])
    ignored_files.set_ignored(path, True)
    assert ignored_files.split(folder, problems) == ([], ["Season 01/Show S01E05.mkv"])

    path.write_bytes(b"y" * 200)  # replaced by another download
    os.utime(path, (1, 1))
    assert ignored_files.split(folder, problems) == (problems, [])

    ignored_files.set_ignored(path, True)
    ignored_files.set_ignored(path, False)
    assert ignored_files.split(folder, problems) == (problems, [])
