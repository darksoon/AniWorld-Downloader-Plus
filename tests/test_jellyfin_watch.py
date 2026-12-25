"""Series watched in Jellyfin lately, by the name of their folder."""

from datetime import UTC, datetime, timedelta

import niquests
import pytest

from aniworld_plus.web import jellyfin_watch
from aniworld_plus.web.views import ADMIN_ENDPOINTS

KEY = "0123456789abcdef"


def ago(days):
    at = datetime.now(UTC) - timedelta(days=days)
    return at.strftime("%Y-%m-%dT%H:%M:%S.1234567Z")


def seen(series, days):
    return {"SeriesId": series, "UserData": {"LastPlayedDate": ago(days)}}


class Answer:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code != 200:
            raise niquests.HTTPError(response=self)

    def json(self):
        return self.data


@pytest.fixture
def server(monkeypatch):
    """Two people; the second one watched "Show" later and further."""
    monkeypatch.setenv("ANIWORLD_JELLYFIN_URL", "http://jelly:8096/")
    monkeypatch.setenv("ANIWORLD_JELLYFIN_API_KEY", KEY)
    monkeypatch.setitem(jellyfin_watch._held, "for", None)
    played = {
        "a": [seen("s1", 9), seen("s1", 12), seen("s2", 90), {"SeriesId": "s3"}],
        "b": [seen("s1", 2), seen("s4", 3)],
    }
    paths = {"s1": "/media/tv/Show (2020)/", "s4": "D:\\TV\\Other"}
    left = {"a": 7, "b": 0}
    calls = []

    def get(self, url, params=None, **options):
        calls.append(url)
        assert self.headers["Authorization"] == f'MediaBrowser Token="{KEY}"'
        assert options["allow_redirects"] is False
        if url == "http://jelly:8096/Users":
            return Answer([{"Id": "a"}, {"Id": "b"}])
        user = params["userId"]
        if "ids" not in params:
            return Answer({"Items": played[user]})
        return Answer(
            {
                "Items": [
                    {
                        "Id": i,
                        "Path": paths[i],
                        "UserData": {"UnplayedItemCount": left[user]},
                    }
                    for i in params["ids"].split(",")
                ]
            }
        )

    monkeypatch.setattr(niquests.Session, "get", get)
    return calls


def test_the_latest_viewer_counts(server):
    data = jellyfin_watch.watched()
    assert data["on"] and data["error"] is None
    assert set(data["titles"]) == {"Show (2020)", "Other"}
    show = data["titles"]["Show (2020)"]
    assert show["left"] == 0
    assert datetime.now(UTC) - datetime.fromisoformat(show["at"]) < timedelta(days=3)
    asked = len(server)
    assert jellyfin_watch.watched() == data and len(server) == asked
    jellyfin_watch.watched(fresh=True)
    assert len(server) == 2 * asked


@pytest.mark.parametrize(
    "result, error",
    [
        (Answer({}, 401), "refused"),
        (Answer({}, 500), "failed"),
        (Answer({"Items": 1}), "failed"),
        (niquests.ConnectionError("x"), "unreachable"),
    ],
)
def test_a_server_that_does_not_answer_is_only_noted(
    server, monkeypatch, result, error
):
    def get(*args, **kwargs):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(niquests.Session, "get", get)
    assert jellyfin_watch.watched() == {"on": True, "error": error, "titles": {}}


def test_off_without_a_key(server, monkeypatch, client):
    monkeypatch.setenv("ANIWORLD_JELLYFIN_API_KEY", "")
    data = client.get("/api/library/watched").get_json()
    assert data == {"on": False, "error": None, "titles": {}} and server == []
    assert "api.library_watched" in ADMIN_ENDPOINTS


def test_the_key_is_kept_secret(client, monkeypatch):
    monkeypatch.setenv("ANIWORLD_JELLYFIN_API_KEY", "")
    put = client.put
    assert put("/api/settings", json={"jellyfin_key": "a b"}).status_code == 400
    assert put("/api/settings", json={"jellyfin_key": KEY}).status_code == 200
    settings = client.get("/api/settings")
    assert settings.get_json()["jellyfin_key_set"] is True
    assert KEY not in settings.get_data(as_text=True)
    assert put("/api/settings", json={"jellyfin_key": "••••••••"}).status_code == 200
    assert jellyfin_watch.api_key() == KEY
    put("/api/settings", json={"jellyfin_key": ""})
    assert jellyfin_watch.api_key() == ""
