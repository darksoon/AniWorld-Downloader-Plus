# Addons

Mit einem Addon fügst du eine eigene Seite hinzu, ohne Plus selbst zu ändern. Ein Addon ist eine Python-Datei in einem Ordner deiner Wahl. Den Ordner trägst du als `ANIWORLD_ADDONS_DIR` in die `.env` ein und startest Plus neu. Danach steht die Seite auf der Startseite und unter **Einstellungen → Seiten**.

**Wichtig:** Ein Addon darf alles, was Plus darf. Lege nur Dateien in den Ordner, die du gelesen hast.

## Weg 1: Seite eintragen, ohne Programmieren

Das fertige Addon [`crawl4ai_sites.py`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/addons/crawl4ai_sites.py) öffnet Seiten über einen [crawl4ai](https://github.com/unclecode/crawl4ai)-Dienst. Es eignet sich für Seiten, die ihren Inhalt erst per JavaScript laden.

1. Lege `crawl4ai_sites.py` und [`crawl4ai_sites.json`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/addons/crawl4ai_sites.json) in deinen Addon-Ordner.
2. Trage in der `.env` Adresse und Schlüssel des Dienstes ein: `ANIWORLD_BROWSER_URL` und `ANIWORLD_BROWSER_TOKEN`.
3. Trage in der JSON-Datei deine Seiten ein und starte Plus neu.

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

| Feld | Bedeutung |
| --- | --- |
| `key` | Kurzname, klein und ohne Leerzeichen |
| `label` | Name in der Oberfläche |
| `search` | Suchadresse, `{keyword}` steht für den Suchbegriff |
| `film` | Regex, das auf die ganze Adresse einer Filmseite passt |
| `language` | `German Dub` (Standard) oder `English Dub` |
| `wait_for` | optional: CSS-Selektor, der auf der Suchseite erscheinen muss |

Lässt eine Seite den Browser nicht herein, hört das Addon auf und versucht es nicht weiter.

## Weg 2: Eigenes Addon in Python

Kopiere [`_template.py`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/addons/_template.py) ohne den Unterstrich in deinen Addon-Ordner. Vier Stellen sind anzupassen: Adresse und Muster, Film, Suche und Name. So sieht das Gerüst aus:

```python
class Film(FilmPage):
    language = "German Dub"


def search(keyword):
    url = f"{BASE}/?s={quote_plus(keyword)}"
    return Page(url, 200, get_html(url)).cards(FILM)


def register(api):
    api.add_films("example", "Example", FILM, Film, search)
```

- `FilmPage` liest Titel, Jahr, Bild und die bekannten Hoster selbst aus der Seite. Klappt das bei einer Seite nicht, überschreibst du `title`, `release_year` oder `hosters`.
- `cards(muster)` sammelt alle passenden Links einer Seite mit Titel und Bild.
- Genres gibst du als `genres=` und `genre_search=` mit.
- Seiten mit Staffeln brauchen eigene Klassen wie in `aniworld_plus/models` und `api.add_site(...)`.
- Dateien, die mit `_` beginnen, werden übersprungen. Ein fehlerhaftes Addon auch, der Grund steht im Protokoll.
