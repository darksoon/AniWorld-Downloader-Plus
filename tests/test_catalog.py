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


def test_the_first_alias_after_the_title_is_kept():
    page = """
    <li class="series-item"
        data-search="yuuna and the haunted hot springs yunas geisterhaus, yuragi-sou no yuuna-san">
        <a href="/anime/yunas-geisterhaus">Yuuna and the Haunted Hot Springs</a>
    </li>
    <li class="series-item"
        data-search="konosuba: god’s blessing on this wonderful world! kono subarashii sekai ni shukufuku o!, konosuba">
        <a href="/anime/konosuba-gods-blessing-on-this-wonderful-world">KonoSuba: God’s blessing on this wonderful world!</a>
    </li>
    <li class="series-item"
        data-search="that time i got reincarnated as a slime ">
        <a href="/anime/that-time-i-got-reincarnated-as-a-slime">That Time I Got Reincarnated as a Slime</a>
    </li>
    """
    yuuna, konosuba, slime = catalog.parse(page)
    assert "yunasgeisterhaus" in yuuna["keys"]
    assert "yuragisounoyuunasan" in yuuna["keys"]
    assert "konosubarashiisekainishukufukuo" in konosuba["keys"]
    assert slime["keys"] == ["thattimeigotreincarnatedasaslime"]


def test_a_title_with_a_comma_is_not_cut_in_half():
    page = """
    <li class="series-item"
        data-search="so i&#039;m a spider, so what? kumo desu ga, nani ka?, love">
        <a href="/anime/so-im-a-spider-so-what">So I&#039;m a Spider, So What?</a>
    </li>
    """
    (spider,) = catalog.parse(page)
    assert "kumodesuga" in spider["keys"]
    assert "soimaspider" not in spider["keys"]
    assert "soimaspidersowhat" in spider["keys"]


def _entry(title, slug, *aliases):
    keys = sorted({catalog.loose_key(n) for n in (title, *aliases)})
    return {"title": title, "url": catalog.SERIES_BASE + slug, "keys": keys}


def test_a_folder_with_a_year_finds_the_remake(monkeypatch):
    listing = [
        _entry("Fruits Basket", "fruits-basket"),
        _entry("Fruits Basket (2019)", "fruits-basket-2019"),
    ]
    monkeypatch.setattr(catalog, "entries", lambda: listing)
    hit = completeness._catalog_hit("Fruits Basket (2019) [imdbid-tt9]")
    assert hit[1].endswith("fruits-basket-2019")
    assert completeness._catalog_hit("Fruits Basket [imdbid-tt1]")[1].endswith(
        "fruits-basket"
    )
    # a year range that no entry carries falls back to the bare name
    assert completeness._catalog_hit("Fruits Basket (2001-2002)")[1].endswith(
        "fruits-basket"
    )


def test_the_search_prefers_the_title_with_the_bracket():
    results = [
        {"title": "The Office", "url": "https://s.to/serie/the-office"},
        {"title": "The Office (US)", "url": "https://s.to/serie/the-office-us"},
        {"title": "The Office (UK)", "url": "https://s.to/serie/the-office-uk"},
    ]
    assert completeness._pick("The Office (US)", results)[1].endswith("the-office-us")
    remake = [
        {"title": "Shaman King", "url": "https://aniworld.to/anime/stream/shaman-king"},
        {
            "title": "Shaman King (2021)",
            "url": "https://aniworld.to/anime/stream/shaman-king-2021",
        },
    ]
    assert completeness._pick("Shaman King (2021) [imdbid-tt1]", remake)[1].endswith(
        "2021"
    )


def test_a_wrong_cached_match_is_corrected_by_the_catalogue(monkeypatch):
    listing = [
        _entry(
            "Yuuna and the Haunted Hot Springs",
            "yunas-geisterhaus",
            "Yunas Geisterhaus",
        )
    ]
    monkeypatch.setattr(catalog, "entries", lambda: listing)
    db.completeness_store_match(
        "Yunas Geisterhaus", "https://aniworld.to/anime/stream/wrong", "Wrong"
    )
    url, _title, _reason = completeness._match_series_url("Yunas Geisterhaus")
    assert url.endswith("yunas-geisterhaus")
    assert db.completeness_cached_match("Yunas Geisterhaus")["series_url"] == url


def test_a_cached_match_stands_when_the_catalogue_knows_nothing(monkeypatch):
    monkeypatch.setattr(catalog, "entries", list)
    db.completeness_store_match(
        "Some Show", "https://aniworld.to/anime/stream/some-show", "Some"
    )
    assert completeness._match_series_url("Some Show")[0].endswith("some-show")


def test_an_empty_answer_is_not_remembered_as_a_miss(monkeypatch):
    monkeypatch.setattr(catalog, "entries", list)
    monkeypatch.setattr(completeness, "_pace", lambda *a: None)
    monkeypatch.setattr(completeness, "search_query", lambda keyword: [])
    assert completeness._match_series_url("Quiet Show")[2] == "no-match"
    assert not db.completeness_recent_miss("Quiet Show", 3600)


def test_an_old_catalogue_file_is_refreshed_at_once(tmp_path, monkeypatch):
    import json

    path = tmp_path / "aniworld-catalog.json"
    path.write_text(json.dumps({"fetched_at": 9e12, "entries": [{"title": "Old"}]}))
    monkeypatch.setattr(catalog, "_path", lambda: path)
    entries, loaded_at = catalog._load_file()
    assert entries == [{"title": "Old"}]
    assert loaded_at == 0.0
