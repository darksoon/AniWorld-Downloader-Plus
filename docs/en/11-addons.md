# Addons

An addon adds a site of your own without changing Plus itself. It is a Python file in a folder of your choice. Put that folder into the `.env` as `ANIWORLD_ADDONS_DIR` and restart Plus. The site then shows up on the home page and under **Settings → Sites**.

**Important:** an addon can do everything Plus can. Only put files there that you have read.

## Way 1: list a site, no programming

The ready-made addon [`crawl4ai_sites.py`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/addons/crawl4ai_sites.py) opens sites through a [crawl4ai](https://github.com/unclecode/crawl4ai) service. It suits sites that load their content with JavaScript.

1. Put `crawl4ai_sites.py` and [`crawl4ai_sites.json`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/addons/crawl4ai_sites.json) into your addon folder.
2. Set the address and token of the service in the `.env`: `ANIWORLD_BROWSER_URL` and `ANIWORLD_BROWSER_TOKEN`.
3. List your sites in the JSON file and restart Plus.

```json
[
  {
    "key": "example",
    "label": "Example",
    "search": "https://example.org/?s={keyword}",
    "film": "https://example\\.org/film/[\\w-]+/?"
  }
]
```

| Field | Meaning |
| --- | --- |
| `key` | Short name, lower case and without spaces |
| `label` | Name shown in the web UI |
| `search` | Search address, `{keyword}` stands for the search term |
| `film` | Regex that matches the whole address of a film page |
| `language` | `German Dub` (default) or `English Dub` |
| `wait_for` | optional: CSS selector that has to appear on the search page |

If a site does not let the browser in, the addon stops and does not try again.

## Way 2: your own addon in Python

Copy [`_template.py`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/addons/_template.py) without the underscore into your addon folder. Four places need adapting: address and pattern, film, search and name. This is the skeleton:

```python
class Film(FilmPage):
    language = "German Dub"


def search(keyword):
    url = f"{BASE}/?s={quote_plus(keyword)}"
    return Page(url, 200, get_html(url)).cards(FILM)


def register(api):
    api.add_films("example", "Example", FILM, Film, search)
```

- `FilmPage` reads title, year, picture and the known hosters from the page. If that fails for a site, override `title`, `release_year` or `hosters`.
- `cards(pattern)` collects all matching links of a page with title and picture.
- Genres are passed as `genres=` and `genre_search=`.
- Sites with seasons need classes of their own like those in `aniworld_plus/models` and `api.add_site(...)`.
- Files starting with `_` are skipped. So is a broken addon, the log says why.
