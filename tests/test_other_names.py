"""Folders and files another tool named are recognised all the same."""

from types import SimpleNamespace

import pytest

from aniworld_plus.models.common import common, titles
from aniworld_plus.web import db, media, worker

SERIES = "https://aniworld.to/anime/stream/x"


def _show(root, folder, file="X S01E01.mkv", season="Season 1"):
    place = root / folder / season
    place.mkdir(parents=True)
    (place / file).write_bytes(b"x")
    return place / file


def _present(monkeypatch, root, title):
    monkeypatch.setattr(media.paths, "scan_bases", lambda: [root])
    return media.downloaded_episodes(SimpleNamespace(title_cleaned=title))


@pytest.mark.parametrize(
    ("folder", "title"),
    [
        ("Frieren - Beyond Journey's End", "Frieren: Beyond Journey’s End"),
        ("Hensuki_ Are You Willing_", "Hensuki: Are You Willing?"),
        ("Dagashi.Kashi", "Dagashi Kashi"),
    ],
)
def test_punctuation_does_not_hide_a_series(
    client, monkeypatch, tmp_path, folder, title
):
    _show(tmp_path, folder)
    assert _present(monkeypatch, tmp_path, title) == {(1, 1)}


def test_a_matched_folder_is_the_series(client, monkeypatch, tmp_path):
    _show(tmp_path, "Kono Suba")
    title = "KonoSuba: God’s blessing on this wonderful world!"
    assert _present(monkeypatch, tmp_path, title) == set()
    db.completeness_store_match("Kono Suba", SERIES, title)
    assert _present(monkeypatch, tmp_path, title) == {(1, 1)}
    assert title in media.downloaded_folder_names()
    # The next episode goes into the same folder
    assert titles.existing_series_folder(tmp_path, title).name == "Kono Suba"


def test_a_match_on_another_site_and_by_hand_count(client):
    db.completeness_store_match("[sto] Pet Girl", SERIES, "The Pet Girl")
    db.set_folder_match("Yunas Geisterhaus", SERIES, "Yuuna")
    db.completeness_store_miss("Nothing")
    assert db.folder_titles() == {
        "Pet Girl": ["The Pet Girl"],
        "Yunas Geisterhaus": ["Yuuna"],
    }


def test_another_series_stays_another(client, monkeypatch, tmp_path):
    _show(tmp_path, "K-On!")
    _show(tmp_path, "K-On!!")
    assert titles.existing_series_folder(tmp_path, "K-On?") is None
    _show(tmp_path, "Naruto")
    assert _present(monkeypatch, tmp_path, "Naruto Shippuden") == set()


# ------------------------------------------------------- the same episode twice


@pytest.fixture
def episode(tmp_path):
    season = SimpleNamespace(season_number=1, episodes=[])
    return SimpleNamespace(
        url=f"{SERIES}/staffel-1/episode-1",
        episode_number=1,
        season=season,
        selected_path=str(tmp_path),
        _episode_path=tmp_path / "X" / "Season 1" / "X S01E01.mkv",
    )


def _there(monkeypatch, episode, audio="deu", **item):
    monkeypatch.setattr(
        common, "check_downloaded", lambda path: {"audio_langs": {audio}}
    )
    item = {"language": "German Dub", "source": "manual", **item}
    return worker._already_there(episode, item)


@pytest.mark.parametrize("season", ["Season 1", "Season 01", "."])
def test_a_file_with_another_name_is_found(monkeypatch, tmp_path, episode, season):
    file = _show(tmp_path, "X", "X - S01E01 - Title WEBRip-720p.mkv", season)
    assert _there(monkeypatch, episode).samefile(file)


def test_what_is_not_certain_is_loaded(monkeypatch, tmp_path, episode):
    assert _there(monkeypatch, episode) is None
    _show(tmp_path, "X", "X - S01E02.mkv")
    assert _there(monkeypatch, episode) is None
    (tmp_path / "X" / "Season 1" / "Other - S01E01.mkv").write_bytes(b"x")
    assert _there(monkeypatch, episode)
    assert _there(monkeypatch, episode, audio="jpn") is None
    assert _there(monkeypatch, episode, language="German Sub") is None
    for source in ("upgrade", "repair"):
        assert _there(monkeypatch, episode, source=source) is None


def test_a_library_without_series_folders_is_not_searched(
    monkeypatch, tmp_path, episode
):
    (tmp_path / "Other S01E01.mkv").write_bytes(b"x")
    episode._episode_path = tmp_path / "X S01E01.mkv"
    assert _there(monkeypatch, episode) is None


def test_the_queue_does_not_load_it_again(client, monkeypatch, tmp_path, episode):
    file = _show(tmp_path, "X", "X - S01E01 - Title.mkv")
    episode.selected_provider = "VOE"
    episode.download = lambda: pytest.fail("loaded again")
    monkeypatch.setattr(worker.disk_guard, "check", lambda path: None)
    monkeypatch.setattr(
        worker,
        "_build_episode",
        lambda *a: (SimpleNamespace(name="AniWorld"), episode),
    )
    noted = []
    monkeypatch.setattr(worker.history, "record", lambda **row: noted.append(row))
    monkeypatch.setattr(
        common, "check_downloaded", lambda path: {"audio_langs": {"deu"}}
    )
    qid = db.add_to_queue("X", SERIES, [episode.url], "German Dub", "VOE")
    assert worker._process(db.get_queue_item(qid)) == "completed"
    assert [(row["status"], row["path"]) for row in noted] == [("present", file)]
