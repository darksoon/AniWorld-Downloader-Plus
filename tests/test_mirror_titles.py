"""The sister site's episode must be the same episode, not just the same number."""

from types import SimpleNamespace

from aniworld_plus.web import mirror


def ep(de=None, en=None):
    return SimpleNamespace(title_de=de, title_en=en)


def test_the_same_title_passes():
    assert mirror.same_episode(
        ep("Ich habe endlich eine Freundin!"), ep("Ich habe endlich eine Freundin")
    )


def test_another_title_is_refused():
    assert not mirror.same_episode(
        ep("Der Drache erwacht", "The Dragon Awakens"),
        ep("Rückblick auf die Reise", "Recap of the Journey"),
    )


def test_missing_titles_decide_nothing():
    assert mirror.same_episode(ep(), ep("Irgendwas"))


def test_one_matching_language_is_enough():
    assert mirror.same_episode(ep("Folge 3", "The Duel"), ep("Das Duell", "The Duel"))


def test_a_failed_search_is_not_remembered_as_no_twin(monkeypatch):
    monkeypatch.setattr(mirror, "_search", lambda site, kw: None)
    mirror._cache.clear()
    series = SimpleNamespace(
        url="https://aniworld.to/anime/stream/x",
        imdb="tt1",
        title="X",
        title_cleaned="X",
    )
    assert mirror.sister_series_url(series, "sto", "SerienStream") is None
    assert not mirror._cache


def test_titles_are_compared_crosswise():
    # s.to without brackets: the whole (English) title lands in title_de
    assert mirror.same_episode(
        ep("Der Junge im Eisberg", "The Boy in the Iceberg"),
        ep("The Boy in the Iceberg", ""),
    )


def test_two_translations_of_a_short_title_are_not_proof():
    assert mirror.same_episode(ep("Aufbruch"), ep("Die Abreise", ""))


def test_placeholders_and_umlauts():
    assert mirror.same_episode(ep("Episode 5"), ep("Der Anfang vom Ende", ""))
    assert mirror.same_episode(ep("Größe zeigen"), ep("Groesse zeigen", ""))


def test_filler_words_do_not_make_a_match():
    assert not mirror.same_episode(
        ep("Das Ende der Reise"), ep("Das Erwachen des Drachen")
    )
