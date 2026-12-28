"""Vorlage für ein eigenes Addon / template for your own addon.

DE: Kopiere die Datei ohne den Unterstrich am Anfang in deinen Addon-Ordner
    (ANIWORLD_ADDONS_DIR) und passe die Stellen 1 bis 4 an. Dann Plus neu starten.
EN: Copy this file without the leading underscore into your addon folder
    (ANIWORLD_ADDONS_DIR) and adapt the places 1 to 4. Then restart Plus.
"""

import re
from urllib.parse import quote_plus

from aniworld_plus.addon_film import FilmPage
from aniworld_plus.browser_service import Page
from aniworld_plus.models.common.http import get_html

# 1. DE: Adresse der Seite und Muster einer Filmseite (muss ganz passen)
#    EN: address of the site and pattern of a film page (has to match completely)
BASE = "https://example.org"
FILM = re.compile(r"https://example\.org/film/[\w-]+/?")


# 2. DE: Ein Film. Titel, Jahr, Bild und Hoster liest FilmPage selbst aus der Seite.
#       Klappt das bei deiner Seite nicht, überschreibe title, release_year oder hosters.
#    EN: One film. FilmPage reads title, year, picture and hosters from the page.
#       If that fails for your site, override title, release_year or hosters.
class Film(FilmPage):
    language = "German Dub"  # oder/or "English Dub"

    # @property
    # def title(self):
    #     return re.search(r'class="name">(.*?)<', self._html)[1]


# 3. DE: Die Suche. Liefert [{"title": ..., "url": ..., "poster_url": ...}]
#    EN: The search. Returns [{"title": ..., "url": ..., "poster_url": ...}]
def search(keyword):
    url = f"{BASE}/?s={quote_plus(keyword)}"
    return Page(url, 200, get_html(url)).cards(FILM)


# 4. DE: Kurzname (klein, ohne Leerzeichen) und Anzeigename
#    EN: short name (lower case, no spaces) and the name shown
def register(api):
    api.add_films("example", "Example", FILM, Film, search)
