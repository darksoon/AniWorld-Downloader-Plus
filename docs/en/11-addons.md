# Addons

An addon adds a site of your own without changing Plus itself. It is a Python file in a folder of your choice. Put that folder into the `.env` as `ANIWORLD_ADDONS_DIR` and restart Plus. The site then shows up on the home page and under **Settings → Sites**.

**Important:** an addon can do everything Plus can. Only put files there that you have read.

## Structure

```python
import re

from aniworld_plus import browser_service
from aniworld_plus.providers import Provider

PAGE = re.compile(r"https://example\.org/film/[\w-]+/?")


class Film:
    """Like the classes in aniworld_plus/models, e.g. FilmoEpisode."""


def search(keyword):
    page = browser_service.fetch(f"https://example.org/?s={keyword}")[0]
    return [{"title": url.rsplit("/", 1)[-1], "url": url} for url in page.links(PAGE)]


def register(api):
    api.add_site(
        "example",
        "Example",
        Provider(name="Example", episode_pattern=PAGE, episode_cls=Film),
        search,
    )
```

- Every file needs `register(api)`. Files starting with `_` are skipped.
- `search` returns hits with `title`, `url` and, if there is one, `poster_url`.
- Genres work through `genres=` and `genre_search=`.
- A broken addon is skipped, the log says why.

## Sites that need JavaScript

`browser_service.fetch(urls)` opens up to 20 pages at once through a [crawl4ai](https://github.com/unclecode/crawl4ai) service. Its address and token are `ANIWORLD_BROWSER_URL` and `ANIWORLD_BROWSER_TOKEN`. `page.links(pattern)` collects the links of a page. If a site does not let the browser in, `BrowserBlocked` is raised and nothing is tried again.
