"""The local aniworld.to catalogue behind the library's match box."""

import pytest

from aniworld_plus.web import catalog, completeness, db

PAGE = """
<ul>
  <li class="series-item"
      data-search="that time i got reincarnated as a slime, tensei shitara slime datta ken, tensura">
      <a href="/anime/that-time-i-got-reincarnated-as-a-slime">That Time I Got Reincarnated as a Slime</a>
  </li>
  <li class="series-item"
      data-search="konosuba, kono subarashii sekai ni shukufuku wo!">
      <a href="/anime/konosuba-gods-blessing-on-this-wonderful-world">KonoSuba: God&#039;s Blessing on this Wonderful World!</a>
  </li>
  <li class="series-item"
      data-search="konosuba an explosion, megumin">
      <a href="/anime/konosuba-an-explosion-on-this-wonderful-world">KonoSuba: An Explosion on This Wonderful World!</a>
  </li>
</ul>
"""


@pytest.fixture
def entries(monkeypatch):
    parsed = catalog.parse(PAGE)
    monkeypatch.setattr(catalog, "entries", lambda: parsed)
    return parsed


def test_the_page_is_parsed_with_every_name(entries):
    assert [e["url"] for e in entries] == [
        "https://aniworld.to/anime/stream/that-time-i-got-reincarnated-as-a-slime",
        "https://aniworld.to/anime/stream/konosuba-gods-blessing-on-this-wonderful-world",
        "https://aniworld.to/anime/stream/konosuba-an-explosion-on-this-wonderful-world",
    ]
    assert entries[1]["title"] == "KonoSuba: God's Blessing on this Wonderful World!"
    assert "tenseishitaraslimedattaken" in entries[0]["keys"]


def test_an_alternative_title_finds_the_series(entries):
    hits = catalog.search("tensei shitara")
    assert hits[0]["title"] == "That Time I Got Reincarnated as a Slime"


def test_an_exact_name_ranks_first(entries):
    assert catalog.search("konosuba")[0]["url"].endswith("wonderful-world") is True
    assert [h["title"][:12] for h in catalog.search("konosuba")] == [
        "KonoSuba: Go",
        "KonoSuba: An",
    ]


def test_too_short_a_keyword_finds_nothing(entries):
    assert catalog.search("k") == []


def test_an_exact_match_needs_exactly_one_series(entries):
    assert catalog.exact_match(["Tensei Shitara Slime Datta Ken"])[1].endswith(
        "reincarnated-as-a-slime"
    )
    assert catalog.exact_match(["Nothing Like This"]) is None


def test_the_check_matches_a_folder_by_an_alternative_title(entries, monkeypatch):
    def search(keyword):
        raise AssertionError("the catalogue should have answered")

    monkeypatch.setattr(completeness, "search_query", search)
    url, _title, reason = completeness._match_series_url("Tensura")
    assert reason is None
    assert url.endswith("that-time-i-got-reincarnated-as-a-slime")
    assert db.completeness_cached_match("Tensura")["series_url"] == url


def test_a_challenge_page_is_not_taken_as_the_catalogue(monkeypatch):
    class Page:
        text = "<html>checking your browser</html>"

        def raise_for_status(self):
            pass

    monkeypatch.setattr(catalog.GLOBAL_SESSION, "get", lambda *a, **k: Page())
    with pytest.raises(RuntimeError):
        catalog._fetch()


def test_the_endpoint_answers_from_the_catalogue(client, entries):
    response = client.get("/api/library/catalog?q=tensura")
    assert response.status_code == 200
    assert response.get_json()["results"][0]["title"].startswith("That Time")
