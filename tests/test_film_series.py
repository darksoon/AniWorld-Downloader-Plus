"""Which parts of a film series are missing next to the films on disk."""

import json

import pytest

from aniworld_plus.web import db, film_series, media, paths

FILM = "film"


@pytest.fixture
def library(tmp_path, monkeypatch):
    db.init_db()
    with db.get_db() as conn:
        conn.execute("DROP TABLE IF EXISTS homelab_film_series")
        conn.commit()
    monkeypatch.setattr(paths, "scan_bases", lambda: [tmp_path])
    monkeypatch.setattr(film_series, "PAUSE", 0)
    film_series._state.update(running=False, error=None, tried=0.0)
    return tmp_path


def film(root, folder, imdb="", tmdb="", collection=""):
    path = root / folder
    path.mkdir()
    (path / "movie.nfo").write_text(
        f"<movie><title>{folder}</title><imdbid>{imdb}</imdbid>"
        f"<tmdbid>{tmdb}</tmdbid><collectionnumber>99</collectionnumber>"
        + (f"<set>\n <name>{collection}</name></set>" if collection else "")
        + "</movie>",
        encoding="utf-8",
    )
    return path


def part(imdb, title, date="2001-01-01", tmdb=""):
    return {
        "imdb": [imdb] if imdb else [],
        "tmdb": [tmdb] if tmdb else [],
        "de": title,
        "en": f"{title} (en)",
        "date": date,
    }


def store(*groups, asked=()):
    film_series._save(
        "data", {"time": 9_999_999_999, "asked": list(asked), "series": list(groups)}
    )


def group(*parts, name="Zauber", chain=False, key="Q1"):
    return {"id": key, "de": name, "en": name, "chain": chain, "parts": list(parts)}


# ---------------------------------------------------------------------------
# Numbers on disk
# ---------------------------------------------------------------------------
def test_numbers_come_from_the_nfo_or_the_folder(tmp_path):
    a = film(tmp_path, "A (2001)", "tt0000001", "11", "A &amp; B Filmreihe")
    assert media.film_ids(a) == {
        "imdb": "tt0000001",
        "tmdb": "11",
        "set": "A & B Filmreihe",
    }
    for name, expected in (
        ("B (2001) [imdbid-tt0000002]", ("tt0000002", "")),
        ("C (2001) {tmdb-77}", ("", "77")),
        ("D (2001) [imdbid-12]", ("", "")),
    ):
        (tmp_path / name).mkdir()
        ids = media.film_ids(tmp_path / name)
        assert (ids["imdb"], ids["tmdb"]) == expected


def test_kodi_style_numbers_and_a_changed_nfo(tmp_path):
    path = tmp_path / "A"
    path.mkdir()
    nfo = path / "movie.nfo"
    nfo.write_text('<uniqueid type="imdb" default="true">tt0000005</uniqueid>')
    assert media.film_ids(path)["imdb"] == "tt0000005"
    nfo.write_text("<imdbid>tt00000066</imdbid>")
    assert media.film_ids(path)["imdb"] == "tt00000066"


def test_a_series_folder_is_no_film(tmp_path):
    path = tmp_path / "Show [imdbid-tt0000009]"
    path.mkdir()
    (path / "tvshow.nfo").write_text("<tvshow/>")
    assert media.film_ids(path)["imdb"] == ""


def test_the_badge_gets_numbers_and_the_folders_without_one(library):
    film(library, "Hellboy (2019)", "tt2274648")
    (library / "Ponyo (2008)").mkdir()
    found = media.downloaded_titles()
    assert found["imdb"] == ["tt2274648"]
    assert "Ponyo (2008)" in found["unnumbered"]
    assert "Hellboy (2019)" not in found["unnumbered"]
    assert {"Hellboy (2019)", "Ponyo (2008)"} <= set(found["folders"])
    (library / "Hijack" / "Season 02").mkdir(parents=True)
    shows = media.downloaded_titles()["shows"]
    assert shows == [{"names": ["Hijack"], "seasons": [2]}]


# ---------------------------------------------------------------------------
# The page's data
# ---------------------------------------------------------------------------
def test_missing_and_upcoming_are_kept_apart(library):
    film(library, "Zauber 1 (2001)", "tt0000001")
    film(library, "Zauber 2 (2002)", "", "22")
    store(
        group(
            part("tt0000001", "Zauber 1"),
            part("tt0000002", "Zauber 2", "2002", "22"),
            part("tt0000003", "Zauber 3", "2003-05"),
            part("tt0000004", "Zauber 4", "2999"),
            part("", "Zauber 5", ""),
        )
    )
    (series,) = film_series.overview("de")["series"]
    assert [p["state"] for p in series["parts"]] == [
        "have",
        "have",
        "missing",
        "upcoming",
        "upcoming",
    ]
    assert (series["have"], series["missing"], series["upcoming"]) == (2, 1, 2)
    assert film_series.overview("en")["series"][0]["parts"][0]["title"] == (
        "Zauber 1 (en)"
    )


def test_a_series_without_a_film_on_disk_is_not_shown(library):
    film(library, "Other (2001)", "tt0000009")
    store(group(part("tt0000001", "Zauber 1"), part("tt0000002", "Zauber 2")))
    assert film_series.overview()["series"] == []


def test_a_chain_needs_a_collection_where_the_library_knows_them(library):
    film(library, "Crossover (2001)", "tt0000001")
    chain = group(part("tt0000001", "A"), part("tt0000002", "B"), chain=True)
    store(chain)
    assert len(film_series.overview()["series"]) == 1  # no collections at all
    film(library, "Else (2001)", "tt0000009", collection="Else Collection")
    assert film_series.overview()["series"] == []


def test_the_library_names_a_series_and_adds_what_wikidata_lacks(library):
    film(library, "Zauber 1 (2001)", "tt0000001", collection="Der Zauber Filmreihe")
    film(library, "Zauber 7 (2007)", "tt0000007", collection="Der Zauber Filmreihe")
    store(group(part("tt0000001", "Zauber 1"), part("tt0000002", "Zauber 2")))
    (series,) = film_series.overview("de")["series"]
    assert series["name"] == "Der Zauber"
    assert [(p["title"], p["state"]) for p in series["parts"]] == [
        ("Zauber 1", "have"),
        ("Zauber 2", "missing"),
        ("Zauber 7", "have"),
    ]


def test_a_reboots_name_does_not_stand_for_the_whole_series(library):
    film(library, "Trek (2009)", "tt0000001", collection="Trek: Kelvin Filmreihe")
    parts = [part(f"tt000000{i}", f"Trek {i}") for i in range(1, 7)]
    store(group(*parts, name="Trek (Filmreihe)"))
    assert film_series.overview("de")["series"][0]["name"] == "Trek"


def test_a_library_without_numbers_is_empty_not_broken(library):
    (library / "Some Film (2001)").mkdir()
    found = film_series.overview()
    assert (found["series"], found["films"], found["due"]) == ([], 0, False)
    assert film_series.refresh()  # and nobody is asked


def test_a_new_film_makes_the_result_due(library):
    film(library, "A (2001)", "tt0000001")
    assert film_series.overview()["due"]
    store(asked=["tt0000001"])
    assert not film_series.overview()["due"]
    film(library, "B (2001)", "tt0000002")
    assert film_series.overview()["due"]


# ---------------------------------------------------------------------------
# Wikidata
# ---------------------------------------------------------------------------
def _wikidata(films, series, links=()):
    """Answers the module's queries from {id: ...} tables."""

    def ask(query):
        def used(table):
            return [k for k in table if f"wd:{k} " in query.replace("}", " }")]

        if "VALUES ?i" in query:
            prop = "imdb" if "P345" in query else "tmdb"
            return [{"f": k} for k, f in films.items() if f'"{f.get(prop)}"' in query]
        if "P11805" in query:
            return [
                {"f": f, "s": s, "k": "Qx", "kl": e["kind"], "en": e["name"]}
                | ({"c": "5"} if e.get("collection") else {})
                for f in used(films)
                for s, e in series.items()
                if f in e["films"]
            ]
        if "SELECT ?s ?f" in query:
            return [{"s": s, "f": f} for s in used(series) for f in series[s]["films"]]
        if "P155" in query:
            return [
                {"a": a, "b": b}
                for x, y in links
                for a, b in ((x, y), (y, x))
                if a in used(films)
            ]
        rows = []
        for key in used(films):
            f = films[key]
            row = {"f": key, "i": f["imdb"], "kl": f.get("kind", FILM)}
            row |= {"d": f"{f['year']}-01-01T00:00:00Z", "p": "9"}
            rows.append(row | {f.get("lang", "en"): f["name"]})
        return rows

    return ask


def _films(*names, **more):
    return {
        f"Q{i}": {"imdb": f"tt000000{i}", "name": name, "year": 2000 + i}
        | more.get(name, {})
        for i, name in enumerate(names, 1)
    }


def _names(groups):
    return [[p["en"] for p in g["parts"]] for g in groups]


def test_lists_and_universes_are_no_series(monkeypatch):
    monkeypatch.setattr(
        film_series,
        "_ask",
        _wikidata(
            _films("A", "B", "C"),
            {
                "Q10": {
                    "kind": "Wikimedia list article",
                    "name": "x",
                    "films": ["Q1", "Q2"],
                },
                "Q11": {
                    "kind": "shared universe",
                    "name": "x",
                    "films": ["Q1", "Q2"],
                },
                "Q12": {
                    "kind": "film series",
                    "name": "Big Universe",
                    "films": ["Q1", "Q2"],
                },
                "Q13": {"kind": "film series", "name": "A", "films": ["Q1", "Q3"]},
            },
        ),
    )
    assert _names(film_series.fetch([{"imdb": "tt0000001", "tmdb": ""}])) == [
        ["A", "C"]
    ]


def test_the_closest_series_wins_and_shorts_do_not_count(monkeypatch):
    monkeypatch.setattr(
        film_series,
        "_ask",
        _wikidata(
            _films("A", "B", "Short", "Wide", Short={"kind": "animated short film"}),
            {
                "Q10": {
                    "kind": "film series",
                    "name": "All",
                    "films": ["Q1", "Q2", "Q4"],
                },
                "Q11": {
                    "kind": "film trilogy",
                    "name": "AB",
                    "films": ["Q1", "Q2", "Q3"],
                },
            },
        ),
    )
    assert _names(film_series.fetch([{"imdb": "tt0000001", "tmdb": ""}])) == [
        ["A", "B"]
    ]


def test_a_sequel_link_stands_in_for_a_series(monkeypatch):
    monkeypatch.setattr(
        film_series,
        "_ask",
        _wikidata(_films("A", "A 2", "A 3"), {}, [("Q1", "Q2"), ("Q2", "Q3")]),
    )
    (found,) = film_series.fetch([{"imdb": "tt0000001", "tmdb": ""}])
    assert found["chain"]
    assert _names([found]) == [["A", "A 2", "A 3"]]


def test_a_title_that_is_the_same_everywhere_is_read(monkeypatch):
    monkeypatch.setattr(
        film_series,
        "_ask",
        _wikidata(
            _films("Jurassic Park", "B", **{"Jurassic Park": {"lang": "mul"}}),
            {"Q10": {"kind": "film series", "name": "J", "films": ["Q1", "Q2"]}},
        ),
    )
    (found,) = film_series.fetch([{"imdb": "tt0000001", "tmdb": ""}])
    assert found["parts"][0]["de"] == found["parts"][0]["en"] == "Jurassic Park"


def test_only_film_numbers_leave_the_house(library, monkeypatch):
    film(library, "My private folder (2001)", "tt0000001")
    sent = []

    class Answer:
        status_code = 200

        @staticmethod
        def json():
            return {"results": {"bindings": []}}

    def post(url, data, headers, timeout):
        sent.append(json.dumps([url, data, headers]))
        return Answer()

    monkeypatch.setattr("niquests.post", post)
    assert film_series.refresh()
    assert sent and "tt0000001" in sent[0]
    assert not any("private" in s or str(library) in s for s in sent)


def test_a_failed_run_keeps_the_old_result_and_a_fixed_text(library, monkeypatch):
    film(library, "Zauber 1 (2001)", "tt0000001")
    store(group(part("tt0000001", "Zauber 1"), part("tt0000002", "Zauber 2")))

    def post(*_args, **_kwargs):
        raise OSError("secret host 10.0.0.1")

    monkeypatch.setattr("niquests.post", post)
    monkeypatch.setattr(film_series.time, "sleep", lambda s: None)
    assert not film_series.refresh()
    found = film_series.overview()
    assert found["error"] == film_series.ERRORS["offline"]
    assert len(found["series"]) == 1


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
def test_a_series_can_be_hidden_and_brought_back(library, client):
    film(library, "Zauber 1 (2001)", "tt0000001")
    store(group(part("tt0000001", "Zauber 1"), part("tt0000002", "Zauber 2")))
    url = "/api/library/film-series"
    assert client.get(url).get_json()["series"][0]["hidden"] is False
    assert client.post(f"{url}/hide", json={"id": "Q1"}).status_code == 200
    assert client.get(url).get_json()["series"][0]["hidden"] is True
    client.post(f"{url}/hide", json={"id": "Q1", "hidden": False})
    assert client.get(url).get_json()["series"][0]["hidden"] is False
    for bad in ({"id": "Q404"}, {"id": 5}, {}, []):
        assert client.post(f"{url}/hide", json=bad).status_code == 404


def test_a_second_check_does_not_start(library, client, monkeypatch):
    started = []

    class Thread:
        def __init__(self, **options):
            started.append(options["name"])

        def start(self):
            pass

    monkeypatch.setattr(film_series.threading, "Thread", Thread)
    url = "/api/library/film-series/check"
    assert client.post(url).get_json() == {"started": True}
    assert client.post(url).get_json() == {"started": False}
    assert started == ["film-series"]
