# Addons

Mit einem Addon fügst du eine eigene Seite hinzu, ohne Plus selbst zu ändern. Ein Addon ist eine Python-Datei in einem Ordner deiner Wahl. Den Ordner trägst du als `ANIWORLD_ADDONS_DIR` in die `.env` ein und startest Plus neu. Danach steht die Seite auf der Startseite und unter **Einstellungen → Seiten**.

**Wichtig:** Ein Addon darf alles, was Plus darf. Lege nur Dateien in den Ordner, die du gelesen hast.

## Aufbau

```python
import re

from aniworld_plus import browser_service
from aniworld_plus.providers import Provider

PAGE = re.compile(r"https://example\.org/film/[\w-]+/?")


class Film:
    """Wie die Klassen in aniworld_plus/models, z. B. FilmoEpisode."""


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

- Jede Datei braucht `register(api)`. Dateien, die mit `_` beginnen, werden übersprungen.
- `search` liefert Treffer mit `title`, `url` und, wenn vorhanden, `poster_url`.
- Genres sind möglich mit `genres=` und `genre_search=`.
- Ein fehlerhaftes Addon wird übersprungen, der Grund steht im Protokoll.

## Seiten, die JavaScript brauchen

`browser_service.fetch(urls)` öffnet bis zu 20 Seiten auf einmal über einen [crawl4ai](https://github.com/unclecode/crawl4ai)-Dienst. Dessen Adresse und Schlüssel stehen in `ANIWORLD_BROWSER_URL` und `ANIWORLD_BROWSER_TOKEN`. `page.links(muster)` sammelt die Links einer Seite ein. Lässt eine Seite den Browser nicht herein, kommt `BrowserBlocked` und es wird nicht weiter versucht.
