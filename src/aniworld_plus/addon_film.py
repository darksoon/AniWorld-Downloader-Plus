"""Base class for addon sites that have one page per film.

A subclass usually only says how the page is fetched. Title, year, picture,
text and the hosters are read from the page itself; each of them can be
overridden when a site needs it.
"""

import os
import re
from functools import cached_property
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .browser_service import attributes
from .config import Audio, Subtitles, build_provider_attempt_order
from .models.common import ProviderData, check_downloaded, movie_folder_enabled
from .models.common.common import clean_title, download, syncplay, watch
from .models.common.extraction import resolve_stream_url
from .models.common.http import get_html
from .models.common.naming import naming_extension
from .models.common.paths import resolve_download_path
from .models.common.provider_map import host_to_provider

_AUDIO = {"German Dub": Audio.GERMAN, "English Dub": Audio.ENGLISH}


def _text(html):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", html)).split())


class FilmPage:
    """One film. `language` is the dub the site offers."""

    is_movie = True
    language = "German Dub"

    def __init__(
        self, url, selected_path=None, selected_language=None, selected_provider=None
    ):
        self.url = url
        self.selected_path = selected_path
        # A site has one dub: asking for another one has to fail at the download
        self.selected_language = selected_language or self.language
        self.selected_provider = selected_provider or os.getenv(
            "ANIWORLD_PROVIDER", "VOE"
        )

    # --- What an addon may override ---

    def load(self):
        """The HTML of the page."""
        return get_html(self.url)

    @cached_property
    def title(self):
        heading = re.search(
            r"<h1\b[^>]*>(.*?)</h1>", self._html, re.DOTALL | re.IGNORECASE
        )
        title = _text(heading[1]) if heading else ""
        title = title or self._meta("og:title")
        # Not every site marks its title up as a heading
        for pattern in (
            r"""<(\w+)\b[^>]*\bitemprop=["']name["'][^>]*>(.*?)</\1>""",
            r"<(title)\b[^>]*>(.*?)(?:\s[|–-]\s[^<]*)?</title>",
        ):
            if not title and (
                match := re.search(pattern, self._html, re.DOTALL | re.IGNORECASE)
            ):
                title = _text(match[2])
        if not title:
            raise ValueError("The page names no film title")
        return re.sub(r"\s*\((?:19|20)\d{2}\)\s*$", "", title)

    @cached_property
    def release_year(self):
        heading = re.search(
            r"<h1\b[^>]*>(.*?)</h1>", self._html, re.DOTALL | re.IGNORECASE
        )
        for text in (_text(heading[1]) if heading else "", self._meta("og:title")):
            if match := re.search(r"\(((?:19|20)\d{2})\)", text):
                return int(match[1])
        # Lists beside the film carry years as well: only a clear label counts, and
        # no year is better than a wrong one in the file name
        years = set(
            re.findall(
                r"""(?:datePublished["']?|Ver(?:ö|&ouml;)ffentlicht|Release date)"""
                r"""(?:[\s:"'>=]|content|<[^>]*>)*(?:\d{1,2}\.\s?\d{1,2}\.\s?)?"""
                r"((?:19|20)\d{2})\b",
                self._html,
            )
        )
        return int(years.pop()) if len(years) == 1 else None

    @cached_property
    def hosters(self):
        """{hoster: link} of every known hoster the page links or embeds."""
        found = {}
        for value in attributes(self._html):
            if not value.startswith(("http://", "https://", "//")):
                continue
            link = urljoin(self.url, value)
            try:
                name = host_to_provider(urlsplit(link).hostname)
            except ValueError:
                continue
            if name and len(urlsplit(link).path) > 1:
                found.setdefault(name, link)
        return found

    # --- Everything below is what the rest of the program asks for ---

    @cached_property
    def _html(self):
        return self.load()

    def _meta(self, name):
        for tag in re.findall(r"<meta\b[^>]*>", self._html, re.IGNORECASE):
            if re.search(rf"""(?:property|name)=["']{re.escape(name)}["']""", tag):
                match = re.search(r"""content=(["'])(.*?)\1""", tag, re.DOTALL)
                return _text(match[2]) if match else ""
        return ""

    @property
    def title_de(self):
        return self.title

    title_en = title_de

    @property
    def title_cleaned(self):
        return clean_title(self.title)

    @property
    def description(self):
        return self._meta("og:description") or self._meta("description")

    @property
    def poster_url(self):
        image = self._meta("og:image")
        if not image:
            tag = re.search(r"""<img\b[^>]*itemprop=["']image["'][^>]*>""", self._html)
            source = tag and re.search(r"""\bsrc=["']([^"']+)""", tag[0])
            image = unescape(source[1]) if source else ""
        return urljoin(self.url, image) if image else None

    image_url = poster_url
    genres = ()

    @property
    def selected_path(self):
        return self._path

    @selected_path.setter
    def selected_path(self, value):
        self._path = str(resolve_download_path(value))

    @property
    def provider_data(self):
        return ProviderData({(_AUDIO[self.language], Subtitles.NONE): self.hosters})

    def available_providers(self, language=None):
        same = (language or self.selected_language) == self.language
        return tuple(self.hosters) if same else ()

    def provider_attempt_order(self):
        return build_provider_attempt_order(
            self.selected_provider, self.available_providers()
        )

    @property
    def redirect_url(self):
        if self.selected_provider not in self.available_providers():
            raise ValueError(
                f"Not available: {self.selected_language} / {self.selected_provider}"
            )
        return self.hosters[self.selected_provider]

    provider_url = redirect_url

    @property
    def stream_url(self):
        return resolve_stream_url(self)

    @property
    def _file_name(self):
        year = self.release_year
        return f"{self.title_cleaned} ({year})" if year else self.title_cleaned

    @property
    def _base_folder(self):
        path = Path(self.selected_path)
        return path / self._file_name if movie_folder_enabled() else path

    @property
    def _folder_path(self):
        return self._base_folder

    @property
    def _file_extension(self):
        return naming_extension()

    @property
    def _episode_path(self):
        return self._folder_path / f"{self._file_name}.{self._file_extension}"

    @property
    def is_downloaded(self):
        return check_downloaded(self._episode_path)

    download = download
    watch = watch
    syncplay = syncplay
