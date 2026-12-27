"""An upload of the Internet Archive: one video is a film, several a series."""

from functools import cached_property
from urllib.parse import unquote

from ...config import ARCHIVE_PATTERN, Audio, Subtitles
from ..common import ProviderData, run_each
from ..common.common import clean_title
from ..mediathek import MediathekEpisode
from . import api

PROVIDER = "Archive"


def _parts(url):
    """(identifier, season or None, file name or None)."""
    found = ARCHIVE_PATTERN.fullmatch(url)
    if not found:
        raise ValueError(f"Invalid Internet Archive address: {url}")
    season = found["season"]
    name = found["file"]
    return found["id"], int(season) if season else None, unquote(name) if name else None


class ArchiveSeries:
    def __init__(self, url):
        self.identifier, _season, _file = _parts(url)
        self.url = api.series_url(self.identifier)

    @cached_property
    def item(self):
        found = api.item(self.identifier)
        if not found.files:
            raise ValueError(f"No video in this upload: {self.identifier}")
        return found

    @property
    def is_movie(self):
        return len(self.item.files) == 1

    @property
    def title(self):
        return self.item.title

    @property
    def title_cleaned(self):
        # "Titel: 1/2" would lose its slash, a dot at the end its folder
        return clean_title(self.title).rstrip(". ")

    @property
    def description(self):
        return self.item.description

    @property
    def release_year(self):
        return self.item.year or ""

    @property
    def poster_url(self):
        return api.poster_url(self.identifier)

    @property
    def genres(self):
        return []

    @cached_property
    def seasons(self):
        numbers = sorted({file.season for file in self.item.files})
        return [
            ArchiveSeason(api.season_url(self.identifier, number), series=self)
            for number in numbers
        ]


class ArchiveSeason:
    def __init__(self, url, series=None):
        self.url = url
        identifier, season, _file = _parts(url)
        if series is None or series.identifier != identifier:
            series = ArchiveSeries(url)
        self.series = series
        self.season_number = 1 if season is None else season

    @property
    def are_movies(self):
        return self.series.is_movie

    @cached_property
    def episodes(self):
        return [
            ArchiveEpisode(
                api.file_url(self.series.identifier, file.name),
                series=self.series,
                season=self,
            )
            for file in self.series.item.files
            if self.are_movies or file.season == self.season_number
        ]

    @property
    def episode_count(self):
        return len(self.episodes)

    def download(self):
        return run_each(self.episodes, "download")

    def watch(self):
        return run_each(self.episodes, "watch")

    def syncplay(self):
        return run_each(self.episodes, "syncplay")


class ArchiveEpisode(MediathekEpisode):
    """Stored and named like a programme of the Mediathek."""

    provider = PROVIDER

    def __init__(
        self,
        url,
        selected_path=None,
        selected_language=None,
        selected_provider=None,
        series=None,
        season=None,
    ):
        self.url = url
        _identifier, _season, self._file = _parts(url)
        self.series = series or ArchiveSeries(url)
        self._season = season
        self.selected_path = selected_path

    @property
    def is_movie(self):
        return self.series.is_movie

    @cached_property
    def file(self):
        files = self.series.item.files
        for file in files:
            if file.name == self._file or (self._file is None and self.is_movie):
                return file
        raise ValueError(f"No longer in the Internet Archive: {self.url}")

    @property
    def season(self):
        if self._season is None:
            url = api.season_url(self.series.identifier, self.season_number)
            self._season = ArchiveSeason(url, series=self.series)
        return self._season

    @property
    def season_number(self):
        return 1 if self.is_movie else self.file.season

    @property
    def episode_number(self):
        return 1 if self.is_movie else self.file.number

    @property
    def title_de(self):
        return "" if self.is_movie else self.file.title

    @property
    def runtime_min(self):
        return self.file.seconds // 60

    @property
    def video_url(self):
        return api.video_url(self.series.identifier, self.file.name)

    @property
    def provider_data(self):
        return ProviderData(
            {(Audio.GERMAN, Subtitles.NONE): {PROVIDER: self.video_url}}
        )

    def provider_link(self, language=None, provider=None):
        return self.video_url

    @property
    def redirect_url(self):
        return self.video_url

    provider_url = redirect_url
