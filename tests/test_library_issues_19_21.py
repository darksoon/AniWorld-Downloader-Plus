"""Banana's issues #19 (other library) and #21 (numbering differs)."""

from types import SimpleNamespace

from aniworld_plus.web import completeness


def _episodes(season, count):
    s = SimpleNamespace(season_number=season)
    return [
        SimpleNamespace(
            season=s,
            episode_number=n,
            url=f"https://aniworld.to/anime/stream/x/staffel-{season}/episode-{n}",
        )
        for n in range(1, count + 1)
    ]


def test_one_season_of_24_where_the_site_has_two_of_12():
    have = {(1, n): [f"S01E{n:02d}.mkv"] for n in range(1, 25)}
    orphans = completeness.orphan_episodes(
        [(1, _episodes(1, 12)), (2, _episodes(2, 12))], have
    )
    assert orphans == [[1, n] for n in range(13, 25)]


def test_split_seasons_where_the_site_has_one_long_season():
    have = {
        (s, n): ["f"]
        for s, count in ((1, 90), (2, 30), (3, 30))
        for n in range(1, count + 1)
    }
    orphans = completeness.orphan_episodes([(1, _episodes(1, 150))], have)
    assert len(orphans) == 60 and orphans[0] == [2, 1]


def test_specials_and_tagged_files_are_not_orphans():
    have = {(0, 1): ["sp.mkv"], (1, 13): ["tagged.mkv"], (1, 14): ["loose.mkv"]}
    orphans = completeness.orphan_episodes(
        [(1, _episodes(1, 12))], have, owned={"tagged.mkv"}
    )
    assert orphans == [[1, 14]]


def test_no_online_list_means_no_orphans():
    assert completeness.orphan_episodes([], {(1, 1): ["a"]}) == []


def _row(where, missing, languages=("German Dub",), **extra):
    return {
        "folder": "Show",
        "where": where,
        "series_url": "https://aniworld.to/anime/stream/show",
        "status": "incomplete" if missing else "complete",
        "missing": len(missing),
        "missing_episodes": list(missing),
        "languages": list(languages),
        **extra,
    }


U = "https://aniworld.to/anime/stream/show/staffel-{}/episode-{}"


def test_episodes_in_another_library_are_not_missing():
    s1 = [U.format(1, n) for n in (1, 2)]
    s2 = [U.format(2, n) for n in (1, 2)]
    a = _row("Anime", s2)  # has season 1
    b = _row("Anime 2", s1)  # has season 2
    completeness.link_libraries([a, b])
    assert a["status"] == b["status"] == "complete"
    assert a["elsewhere"] == {s2[0]: "Anime 2", s2[1]: "Anime 2"}
    assert b["missing_episodes"] == []


def test_linking_twice_gives_the_same_result_and_can_be_undone():
    s2 = [U.format(2, 1)]
    a = _row("Anime", s2)
    b = _row("Anime 2", [])
    completeness.link_libraries([a, b])
    completeness.link_libraries([a, b])
    assert a["missing"] == 0 and list(a["elsewhere"]) == s2
    b["missing_episodes"] = list(s2)  # the other copy lost it
    b["missing"], b["status"] = 1, "incomplete"
    completeness.link_libraries([a, b])
    assert a["missing_episodes"] == s2 and "elsewhere" not in a
    assert a["status"] == "incomplete"


def test_another_language_or_an_unknown_copy_does_not_count():
    s2 = [U.format(2, 1)]
    a = _row("Anime", s2)
    sub = _row("Sub", [], languages=("German Sub",))
    old = _row("Old", [], waiting=2)  # waiting URLs not known
    completeness.link_libraries([a, sub, old])
    assert a["missing_episodes"] == s2 and a["status"] == "incomplete"
