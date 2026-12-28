"""Seiten über crawl4ai, ohne eine Zeile Python / sites through crawl4ai, no Python.

DE: Lege diese Datei und crawl4ai_sites.json in deinen Addon-Ordner und trage in der
    JSON-Datei deine Seiten ein. crawl4ai öffnet sie als normaler Browser, das hilft
    bei Seiten, die ihren Inhalt erst per JavaScript laden. Sperrt eine Seite den
    Browser aus, hört das Addon auf.
EN: Put this file and crawl4ai_sites.json into your addon folder and list your sites
    in the JSON file. crawl4ai opens them as an ordinary browser, which helps with
    sites that load their content with JavaScript. If a site locks the browser out,
    the addon stops.

    key       Kurzname / short name, e.g. "example"
    label     Anzeigename / name shown
    search    Suchadresse mit {keyword} / search address with {keyword}
    film      Regex einer Filmseite / regex of a film page
    language  "German Dub" (Standard/default) oder/or "English Dub"
    wait_for  optional: CSS-Selektor, auf den gewartet wird / CSS selector to wait for
"""

import json
import re
from pathlib import Path
from urllib.parse import quote_plus

from aniworld_plus import browser_service
from aniworld_plus.addon_film import FilmPage

CONFIG = Path(__file__).with_suffix(".json")


def _add(api, site):
    pattern = re.compile(site["film"])
    address = site["search"]
    wait_for = site.get("wait_for")
    if "{keyword}" not in address or not address.startswith(("http://", "https://")):
        raise ValueError(f"search needs an address with {{keyword}}: {site['key']}")
    if site.get("language", "German Dub") not in ("German Dub", "English Dub"):
        raise ValueError(f"Unknown language: {site['key']}")

    class Film(FilmPage):
        language = site.get("language", "German Dub")

        def load(self):
            return browser_service.fetch(self.url)[0].html

    def search(keyword):
        url = address.replace("{keyword}", quote_plus(keyword))
        page = browser_service.fetch(url, wait_for=wait_for)[0]
        return [card for card in page.cards() if pattern.fullmatch(card["url"])]

    api.add_films(site["key"], site["label"], pattern, Film, search)


def register(api):
    for site in json.loads(CONFIG.read_text(encoding="utf-8")):
        _add(api, site)
