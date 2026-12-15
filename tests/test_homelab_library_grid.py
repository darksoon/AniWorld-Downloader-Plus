"""Homelab library grid: poster thumbnails from the title folders."""

import pytest

from aniworld.web import library_poster


@pytest.fixture(autouse=True)
def thumbs_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(library_poster, "THUMB_DIR", tmp_path / "thumbs")


def test_a_title_without_a_poster_is_a_404(client, episode_file):
    episode_file("Naruto", 1, 1)
    assert client.get("/api/library/poster?folder=Naruto").status_code == 404


def test_folder_jpg_is_served(client, episode_file, monkeypatch):
    path = episode_file("Naruto", 1, 1)
    (path.parent.parent / "folder.jpg").write_bytes(b"\xff\xd8poster")
    monkeypatch.setattr(library_poster.shutil, "which", lambda name: None)
    response = client.get("/api/library/poster?folder=Naruto")
    assert response.status_code == 200
    assert response.data == b"\xff\xd8poster"
    assert "max-age" in response.headers["Cache-Control"]


def test_a_named_poster_file_is_found(tmp_path):
    (tmp_path / "Movie (2020)-poster.jpg").write_bytes(b"x")
    (tmp_path / "Movie (2020).mkv").write_bytes(b"x")
    assert library_poster.find_poster(tmp_path).name == "Movie (2020)-poster.jpg"


def test_poster_beats_folder(tmp_path):
    (tmp_path / "folder.jpg").write_bytes(b"x")
    (tmp_path / "poster.jpg").write_bytes(b"x")
    assert library_poster.find_poster(tmp_path).name == "poster.jpg"


@pytest.mark.parametrize("folder", ["../../etc", "..", "a/b", ""])
def test_the_poster_refuses_traversal(client, folder):
    assert client.get(f"/api/library/poster?folder={folder}").status_code == 404


def test_a_failing_ffmpeg_falls_back_to_the_original(tmp_path, monkeypatch):
    source = tmp_path / "folder.jpg"
    source.write_bytes(b"x")
    monkeypatch.setattr(library_poster.shutil, "which", lambda name: "/bin/false")
    assert library_poster.thumbnail(source) == source
    assert not list((tmp_path / "thumbs").rglob("*.jpg"))


def test_the_library_page_has_the_grid(client):
    html = client.get("/library").get_data(as_text=True)
    assert 'id="libraryGrid"' in html
    assert "mf/library_grid.js" in html
