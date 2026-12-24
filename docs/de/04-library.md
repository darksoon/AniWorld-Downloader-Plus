# Bibliothek & Vollständigkeit

[← Rundgang](03-web-ui.md) · **English:** [Library](../en/04-library.md)

## Wie Plus deine Ordner liest

Plus erwartet den Aufbau, den Medienserver nutzen:

```
Downloads/
└── Frieren - Beyond Journey's End (2023) [imdbid-tt22248376]/
    ├── poster.jpg                      (optional, von Jellyfin/Sonarr)
    ├── Season 01/
    │   ├── Frieren - Beyond Journey's End S01E001.mkv
    │   └── ...
    └── Season 00/                      (Specials, OVAs)
```

- Folgen werden an `S01E001`, `S1E1`, `1x01` und ähnlichen Mustern erkannt.
- Bibliotheken von Sonarr oder Jellyfin funktionieren, wie sie sind. Mit **In vorhandenen Bibliotheksordner einsortieren** (Einstellungen → Downloads) kommen neue Folgen in den vorhandenen Ordner statt in einen zweiten.
- Sprach-Unterordner (`german-dub/`, `german-sub/` …) werden unterstützt, wenn die **Sprachtrennung** an ist.

## Seite Bibliothek

### Raster

<img src="../images/de/library-grid.webp" width="820">

- Eine Karte pro Titel mit Poster und Stand (*Vollständig*, *n fehlen*, *kaputte Datei*, *Synchro kommt noch*).
- **Poster:** `poster.jpg` / `folder.jpg` im Ordner. Fehlt die Datei, nimmt Plus das Poster der zugeordneten Serie von der Seite (nach der ersten Vollständigkeitsprüfung, im Hintergrund geladen).
- **Filter:** Alle, Unvollständig, Dateiprobleme, Vollständig – in beiden Ansichten.
- **Aktualisieren** liest die Ordner neu ein. Plus merkt sich den Ordnerscan und liest einen Titel nur neu, wenn sich in seinem Ordner etwas geändert hat. Beim Zurückkommen ist die Liste deshalb sofort da.

### Liste / Ordneransicht

<img src="../images/de/library-list.webp" width="820">

Der Ordnerbaum mit denselben Filtern. Ein Klick auf einen Titel öffnet seine Serienseite.

## Vollständigkeitsprüfung

**Vollständigkeit prüfen** vergleicht jeden Titel mit der Folgenliste online:

- *Vollständig* – alles, was es in deiner Sprache gibt, ist da.
- *n fehlen* – Folgen, die es online in deiner Sprache gibt, aber nicht auf der Platte.
- *n noch nicht auf German Dub* (auf der Karte *Synchro kommt noch*) – Folgen, die es online gibt, aber noch nicht in deiner Sprache (z. B. die deutsche Synchro kommt noch). Sie stehen getrennt und zählen nicht als fehlend.
- *Online nicht gefunden* – der Titel ließ sich keiner Serie zuordnen. Drück **Zuordnen** an der Zeile, tipp ein paar Buchstaben und wähl die richtige Serie aus den Vorschlägen; die Zeile zeigt dann *Von Hand zugeordnet*.

Folgen, die du nie haben willst (z. B. Specials), hakst du an und blendest sie mit **n ignorieren** aus; **Wieder anzeigen** unter *Ignoriert* holt sie zurück.

Optionen:

- **Umfang** – alle Bibliotheken prüfen oder nur eine.
- **Prüfung abbrechen** – stoppt eine laufende Prüfung; alles bis dahin Geprüfte bleibt, die Zeilen der anderen Bibliotheken bleiben vom letzten Lauf.
- **Alles Fehlende laden** – reiht alle fehlenden Folgen auf einmal ein (läuft im Hintergrund weiter, auch wenn das Handy-Display ausgeht).
- Pro Titel: **Fehlende laden**, oder den Titel öffnen und einzelne Folgen anhaken.
- **Wolke / Glocke** pro Serie: in Auto-Sync aufnehmen, Telegram-Pushes schicken. **Alle an / alle aus** setzt das für eine ganze Bibliothek.

Das Ergebnis wird zwischengespeichert (`ANIWORLD_COMPLETENESS_CACHE_TTL`), die nächste Prüfung fragt also nur ab, was sich geändert hat. **Einstellungen → Bibliothek → Vollständigkeits-Cache leeren** erzwingt einen kompletten Neuscan.

Nach der ersten Prüfung von Hand läuft sie einmal pro Woche von selbst, möglichst nachts. `ANIWORLD_COMPLETENESS_DAYS` ändert den Abstand in Tagen, `0` schaltet das ab.

## Kaputte und doppelte Dateien

Mit `ANIWORLD_CHECK_FILE_HEALTH=1` (Standard) prüft die Vollständigkeitsprüfung jede Videodatei einmal (zwischengespeichert) und meldet:

- **Kaputt** – nicht lesbar, ohne Ton oder abgeschnitten.
- **Doppelt** – dieselbe Folge zweimal (z. B. `S01E003.mkv` und `S01E003 (1).mkv`).

Auf der Serienseite hat jede Problemdatei einen Knopf, der sie löscht und die Folge neu einreiht. **Alle kaputten Dateien ersetzen (n)** macht das für alle auf einmal. Der Ersatz wird zuerst unter einem vorläufigen Namen geladen; die alte Datei verschwindet erst, wenn die neue vollständig ist.

## Serienseite

Ein Klick auf einen Titel zeigt ihn Staffel für Staffel: was du hast (mit Flagge für die Sprache deiner Kopie), was fehlt, was es online in welcher Sprache gibt („Online auf“) und den Grund für jede Lücke. Von hier lädst du einzelne Folgen, ersetzt eine Datei oder entfernst ein Duplikat.

Weiter: **[Auto-Sync & Merkliste →](05-autosync-watchlist.md)**
