"""Load additional sites from a folder outside the package.

Nothing is loaded unless ANIWORLD_ADDONS_DIR names a folder. Every `*.py` file
in it is one addon and has a `register(api)` function that calls
`api.add_site(...)`. An addon runs with all rights of the program, so only
files somebody has read belong there. A broken addon is logged and skipped.
"""

import importlib.util
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .logger import get_logger

logger = get_logger(__name__)

_KEY = re.compile(r"[a-z][a-z0-9_]{1,30}")


@dataclass(frozen=True)
class AddonSite:
    key: str
    label: str
    provider: object
    search: object
    genres: object = None
    genre_search: object = None
    films: bool = False


_sites = {}


class AddonApi:
    """What an addon gets to work with."""

    def __init__(self, taken_keys, taken_names):
        self._keys, self._names = set(taken_keys), set(taken_names)
        self.added = []

    def add_site(self, key, label, provider, search, genres=None, genre_search=None):
        """Add a site.

        provider: a providers.Provider with the URL patterns and model classes.
        search(keyword): a list of {"title", "url", "poster_url"}.
        genres(): a list of {"name", "slug"}; genre_search(slug, limit): hits.
        """
        if not _KEY.fullmatch(key):
            raise ValueError(f"Invalid site key: {key!r}")
        if key in self._keys or provider.name in self._names:
            raise ValueError(f"Site already exists: {key}")
        if not callable(search) or bool(genres) != bool(genre_search):
            raise ValueError(f"Incomplete site: {key}")
        films = provider.season_cls is None
        self._keys.add(key)
        self._names.add(provider.name)
        self.added.append(
            AddonSite(key, str(label), provider, search, genres, genre_search, films)
        )

    def add_films(self, key, label, pattern, film, search, **genres):
        """Add a site with one page per film; film is an addon_film.FilmPage."""
        from .providers import Provider

        self.add_site(
            key,
            label,
            Provider(
                name=str(label),
                series_pattern=pattern,
                episode_pattern=pattern,
                series_cls=film,
                episode_cls=film,
            ),
            search,
            **genres,
        )


def load(taken_keys, taken_names):
    """Load the folder once at start; called by providers.py only."""
    _sites.clear()
    folder = os.environ.get("ANIWORLD_ADDONS_DIR", "").strip()
    if not folder:
        return
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        logger.warning("The addon folder does not exist")
        return
    for file in sorted(folder.glob("*.py")):
        if file.name.startswith("_"):
            continue
        name = f"aniworld_plus_addon_{file.stem}"
        api = AddonApi(
            {*taken_keys, *_sites},
            {*taken_names, *(site.provider.name for site in _sites.values())},
        )
        try:
            spec = importlib.util.spec_from_file_location(name, file)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            module.register(api)
        except Exception:
            sys.modules.pop(name, None)
            logger.exception("Addon %s could not be loaded", file.name)
            continue
        _sites.update({site.key: site for site in api.added})
        logger.info("Addon %s loaded (%d sites)", file.name, len(api.added))


def sites():
    """{key: AddonSite} of everything that was loaded."""
    from . import providers  # noqa: F401 - importing it loads the addons

    return dict(_sites)
