"""Sister-site fallback (aniworld.to <-> s.to) when every hoster fails."""

from types import SimpleNamespace

from aniworld_plus.web import mirror


class _Ep:
    def __init__(self, url):
        self.url = url
        self.provider_data = {"x": 1}


class FakeSto:
    name = "SerienStream"


class FakeAni:
    name = "AniWorld"


def _setup(monkeypatch, imdb="tt1", hits=None):
    mirror._cache.clear()
    hits = hits if hits is not None else [{"url": "https://s.to/serie/koori"}]
    monkeypatch.setattr(mirror, "_search", lambda site, kw: hits)

    def resolve(url):
        if "s.to" in url:
            return SimpleNamespace(
                name="SerienStream",
                series_cls=lambda url: SimpleNamespace(url=url, imdb=imdb),
            )
        return SimpleNamespace(name="AniWorld")

    monkeypatch.setattr(mirror, "resolve_provider", resolve)
    monkeypatch.setattr(mirror, "normalize_url", lambda u: u)


def _original():
    class AniworldEpisode:
        url = "https://aniworld.to/anime/stream/ramparts/staffel-2/episode-11"
        series = SimpleNamespace(
            url="https://aniworld.to/anime/stream/ramparts",
            title="The Ramparts of Ice",
            title_cleaned="The Ramparts of Ice",
            imdb="tt1",
        )
        _base_folder = "/lib/The Ramparts of Ice"
        _episode_path = (
            "/lib/The Ramparts of Ice/Season 2/The Ramparts of Ice S02E11.mkv"
        )

    return AniworldEpisode()


def test_applies_only_when_every_hoster_failed(monkeypatch):
    monkeypatch.delenv("ANIWORLD_MIRROR_FALLBACK", raising=False)
    ani = SimpleNamespace(name="AniWorld")
    assert mirror.applies(ani, "Download failed for all providers. VOE: ...")
    assert not mirror.applies(ani, "disk full")
    assert not mirror.applies(
        SimpleNamespace(name="Kinox"), "Download failed for all providers"
    )
    monkeypatch.setenv("ANIWORLD_MIRROR_FALLBACK", "0")
    assert not mirror.applies(ani, "Download failed for all providers")


def test_same_episode_on_sister_site_keeps_the_original_path(monkeypatch):
    _setup(monkeypatch)
    built = []

    class SerienstreamEpisode(_Ep):
        pass

    def build(url):
        built.append(url)
        return SerienstreamEpisode(url)

    twin = mirror.mirror_episode(_original(), build)
    assert built == ["https://s.to/serie/koori/staffel-2/episode-11"]
    assert twin._SerienstreamEpisode__episode_path.endswith(
        "The Ramparts of Ice S02E11.mkv"
    )
    assert twin._SerienstreamEpisode__base_folder == "/lib/The Ramparts of Ice"
    # Tagged as the aniworld episode, so the library keeps owning the file
    assert twin._mirror_source_url == _original().url


def test_namesake_with_other_imdb_is_not_used(monkeypatch):
    _setup(monkeypatch, imdb="tt999")
    assert mirror.mirror_episode(_original(), lambda u: _Ep(u)) is None


def test_missing_episode_on_sister_site_gives_none(monkeypatch):
    _setup(monkeypatch)

    class Gone:
        url = "x"

        @property
        def provider_data(self):
            raise ValueError("404")

    assert mirror.mirror_episode(_original(), lambda u: Gone()) is None
