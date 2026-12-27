"""ARD, ZDF, ARTE and the other public broadcasters as a site of its own.

A programme with numbered episodes ("(S03/E06)" in the title) is a series, all
others stand alone like a movie. There is one source per programme, named
"Mediathek" where other sites list their hosters.
"""

import re
from functools import cached_property
from pathlib import Path

from ...config import MEDIATHEK_PATTERN, Audio, Subtitles
from ..common import ProviderData, check_downloaded, movie_folder_enabled, run_each
from ..common.common import clean_title
from ..common.common import download as episode_download
from ..common.common import syncplay as episode_syncplay
from ..common.common import watch as episode_watch
from ..common.extraction import resolve_stream_url
from ..common.naming import _tied_folder, naming_extension
from ..common.paths import resolve_download_path
from . import api

PROVIDER = "Mediathek"
LANGUAGE = "German Dub"

# Topics that only say what kind of programme it is
_PLAIN_TOPIC_RE = re.compile(
    r"(?i)^(?:(?:spiel|fernseh|kino|kinder|kurz|dokumentar)?filme?\b.*"
    r"|.*\bmärchen\b.*|.*märchen(?:-klassiker)?|.*\bfilm(?:e|mittwoch|debüt)?\b.*"
    r"|(?:doku|reportage)s?\b.*|.*(?:doku|dokus|dokumentation(?:en)?))$"
)


class MediathekSeries:
    def __init__(self, url):
        if not MEDIATHEK_PATTERN.fullmatch(url):
            raise ValueError(f"Invalid Mediathek address: {url}")
        self._given = api.parse_url(url)
        # Built from an episode it still is the series, by its own address
        self.url = url if self.is_movie else api.series_url(self.topic)

    @property
    def is_movie(self):
        return "sendung" not in self._given

    @property
    def topic(self):
        return self._given.get("sendung") or self._given.get("thema") or ""

    @cached_property
    def programmes(self):
        if self.is_movie:
            found = api.single(
                self.topic, self._given["titel"], self._given.get("datum")
            )
            return [found] if found else []
        return api.episodes_of(self.topic)

    @property
    def _first(self):
        if not self.programmes:
            raise ValueError(f"No longer in the Mediathek: {self.title}")
        return self.programmes[0]

    @cached_property
    def title(self):
        if not self.is_movie:
            return self.topic
        # "SOKO (8/15)" would lose its slash in a file name
        title = re.sub(r"\((\d+)/(\d+)\)", r"(Teil \1 von \2)", self._given["titel"])
        if "datum" in self._given:
            title += " vom " + ".".join(reversed(self._given["datum"].split("-")))
        if _PLAIN_TOPIC_RE.match(self.topic) or api.key(self.topic) in api.key(title):
            return title
        return f"{self.topic} - {title}"

    @property
    def title_cleaned(self):
        return clean_title(self.title)

    @property
    def description(self):
        return self._first.description

    @property
    def release_year(self):
        return self._first.year or ""

    @cached_property
    def poster_url(self):
        return api.picture(self._first.page)

    @property
    def genres(self):
        return []

    @cached_property
    def seasons(self):
        if self.is_movie:
            return [MediathekSeason(self.url, series=self)]
        numbers = sorted({p.season for p in self.programmes})
        return [
            MediathekSeason(api.series_url(self.topic, number), series=self)
            for number in numbers
        ]


class MediathekSeason:
    def __init__(self, url, series=None):
        self.url = url
        given = api.parse_url(url)
        if series is None or api.key(series.topic) != api.key(
            given.get("sendung") or given.get("thema") or ""
        ):
            series = MediathekSeries(url)
        self.series = series
        self.season_number = 1 if self.are_movies else given.get("staffel", 1)

    @property
    def are_movies(self):
        return self.series.is_movie

    @cached_property
    def episodes(self):
        if self.are_movies:
            return [MediathekEpisode(self.url, series=self.series, season=self)]
        return [
            MediathekEpisode(
                api.series_url(self.series.topic, p.season, p.number),
                series=self.series,
                season=self,
            )
            for p in self.series.programmes
            if p.season == self.season_number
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


class MediathekEpisode:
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
        self.series = series or MediathekSeries(url)
        self._season = season
        self._given = api.parse_url(url)
        self.is_movie = self.series.is_movie
        self.selected_path = selected_path

    @property
    def season(self):
        if self._season is None:
            self._season = MediathekSeason(self.url, series=self.series)
        return self._season

    @property
    def season_number(self):
        return 1 if self.is_movie else self._given.get("staffel", 1)

    @property
    def episode_number(self):
        return 1 if self.is_movie else self._given.get("folge", 1)

    @cached_property
    def programme(self):
        for programme in self.series.programmes:
            if self.is_movie or (programme.season, programme.number) == (
                self.season_number,
                self.episode_number,
            ):
                return programme
        raise ValueError(f"No longer in the Mediathek: {self.series.title}")

    @property
    def title(self):
        return self.title_de or self.series.title

    @property
    def title_de(self):
        return "" if self.is_movie else self.programme.title

    @property
    def title_en(self):
        return ""

    @property
    def title_cleaned(self):
        return self.series.title_cleaned

    @property
    def is_series(self):
        return not self.is_movie

    @property
    def runtime_min(self):
        return self.programme.seconds // 60

    @property
    def release_year(self):
        return self.series.release_year

    @property
    def poster_url(self):
        return self.series.poster_url

    @property
    def selected_path(self):
        return self._selected_path

    @selected_path.setter
    def selected_path(self, value):
        self._selected_path = str(resolve_download_path(value))

    # There is one track and one source, whatever the defaults ask for
    @property
    def selected_language(self):
        return LANGUAGE

    @selected_language.setter
    def selected_language(self, value):
        pass

    @property
    def selected_provider(self):
        return self.provider

    @selected_provider.setter
    def selected_provider(self, value):
        pass

    @property
    def provider_data(self):
        return ProviderData(
            {(Audio.GERMAN, Subtitles.NONE): {PROVIDER: self.programme.video}}
        )

    def available_providers(self, language=None):
        return (self.provider,)

    def provider_attempt_order(self):
        return (self.provider,)

    def provider_link(self, language=None, provider=None):
        return self.programme.video

    @property
    def redirect_url(self):
        return self.programme.video

    provider_url = redirect_url

    @property
    def stream_url(self):
        return resolve_stream_url(self)

    @property
    def _movie_basename(self):
        year = self.release_year
        return f"{self.title_cleaned} ({year})" if year else self.title_cleaned

    @property
    def _base_folder(self):
        path = Path(self.selected_path)
        if not self.is_movie:
            # A folder the library tied to this series by hand comes first
            return _tied_folder(path, self) or path / self.title_cleaned
        return path / self._movie_basename if movie_folder_enabled() else path

    @property
    def _folder_path(self):
        if self.is_movie:
            return self._base_folder
        return self._base_folder / f"Season {self.season_number:02d}"

    @property
    def _file_name(self):
        if self.is_movie:
            return self._movie_basename
        return (
            f"{self.title_cleaned} S{self.season_number:02d}E{self.episode_number:02d}"
        )

    @property
    def _file_extension(self):
        return naming_extension()

    @property
    def _episode_path(self):
        return self._folder_path / f"{self._file_name}.{self._file_extension}"

    @property
    def is_downloaded(self):
        return check_downloaded(self._episode_path)

    download = episode_download
    watch = episode_watch
    syncplay = episode_syncplay
