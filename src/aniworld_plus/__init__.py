"""AniWorld Downloader.

The model classes are loaded on first use (PEP 562), so ``import aniworld``
and ``aniworldplus --help`` / ``--version`` do not load the configuration, which
reads and updates the .env file.
"""

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from .models import (
        AnimeIDHentaiEpisode,
        AniworldEpisode,
        AniworldSeason,
        AniworldSeries,
        ArchiveEpisode,
        ArchiveSeason,
        ArchiveSeries,
        BurningSeriesEpisode,
        BurningSeriesSeason,
        BurningSeriesSeries,
        FilmoEpisode,
        FilmPalastEpisode,
        HanimeTVEpisode,
        HanimeTVSeason,
        HanimeTVSeries,
        HentaiHavenEpisode,
        HentaiHavenSeries,
        HentaiTVEpisode,
        KinoxEpisode,
        KinoxSeason,
        KinoxSeries,
        MangaFireToChapter,
        MangaFireToPage,
        MangaFireToSeries,
        MediathekEpisode,
        MediathekSeason,
        MediathekSeries,
        MegaKinoEpisode,
        MoflixEpisode,
        MoflixSeason,
        SerienstreamEpisode,
        SerienstreamSeason,
        SerienstreamSeries,
    )

__all__ = [
    "AnimeIDHentaiEpisode",
    "AniworldEpisode",
    "AniworldSeason",
    "AniworldSeries",
    "ArchiveEpisode",
    "ArchiveSeason",
    "ArchiveSeries",
    "BurningSeriesEpisode",
    "BurningSeriesSeason",
    "BurningSeriesSeries",
    "FilmPalastEpisode",
    "FilmoEpisode",
    "HanimeTVEpisode",
    "HanimeTVSeason",
    "HanimeTVSeries",
    "HentaiHavenEpisode",
    "HentaiHavenSeries",
    "HentaiTVEpisode",
    "KinoxEpisode",
    "KinoxSeason",
    "KinoxSeries",
    "MangaFireToChapter",
    "MangaFireToPage",
    "MangaFireToSeries",
    "MediathekEpisode",
    "MediathekSeason",
    "MediathekSeries",
    "MegaKinoEpisode",
    "MoflixEpisode",
    "MoflixSeason",
    "SerienstreamEpisode",
    "SerienstreamSeason",
    "SerienstreamSeries",
]


def __getattr__(name):
    if name in __all__:
        value = getattr(import_module(".models", __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(__all__))
