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

- Eine Karte pro Titel mit Poster und Balken. Ein Schild trägt nur, wo etwas zu tun ist (*n fehlen*, *kaputte Datei*, *Synchro folgt*).
- **Kacheln** oben: *Alle*, *Folgen fehlen*, *Synchro folgt* filtern die Liste, *Bessere Version* führt zur Seite [Verbessern](#verbessern).
- **Poster:** `poster.jpg` / `folder.jpg` im Ordner. Fehlt die Datei, nimmt Plus das Poster der zugeordneten Serie von der Seite (nach der ersten Vollständigkeitsprüfung, im Hintergrund geladen).
- **Filter** öffnet alle weiteren Filter (auch mehrere zugleich), die Sortierung, die Ansicht und die Wahl, welche Bibliothek geprüft wird.
- **Aktualisieren** liest die Ordner neu ein. Plus merkt sich den Ordnerscan und liest einen Titel nur neu, wenn sich in seinem Ordner etwas geändert hat. Beim Zurückkommen ist die Liste deshalb sofort da.

### Eine Serie daneben

<img src="../images/de/library-series.webp" width="820">

Ein Klick auf eine geprüfte Serie öffnet sie neben der Liste, am Handy als Blatt von unten: jede Staffel mit Balken und Folgen. **n fehlende laden** reiht alles Fehlende ein. Tippst du vorher Folgen an, werden nur diese geladen. Gestrichelt sind Filme und Specials, die kommen nur auf Antippen mit. **Alles zur Serie** führt zur Serienseite mit Zuordnung, Dateiproblemen und Ignorieren.

### Liste / Ordneransicht

<img src="../images/de/library-list.webp" width="820">

Der Ordnerbaum mit denselben Filtern. Ein Klick auf einen Titel öffnet seine Serienseite.

## Verbessern

<img src="../images/de/improve.webp" width="820">

Die Seite **Verbessern** (Seitenleiste, nur für Admins) sammelt, was deiner Sammlung noch fehlt:

- **Fehlende Folgen** – alle Serien mit Lücken. **Laden** nimmt eine Serie, mit den Häkchen lädst du mehrere auf einmal. Das Einreihen läuft auf dem Server weiter, auch wenn du die Seite schließt.
- **Bessere Versionen** – Filme, für die es eine bessere Fassung gibt, mit *Jetzt* und *Neu* nebeneinander. Was besser wird, ist grün. **Jetzt tauschen** nimmt einen Film, **Alle tauschen** alle. Die alte Datei bleibt, bis die neue läuft.
- **Tonspuren** – Dateien, deren Tonspur [keine Sprachangabe](#tonsprache) hat oder deren Sprachen [zeitlich versetzt](#versetzter-ton) laufen.
- **Wartet** – die [Merkliste](05-autosync-watchlist.md#merkliste) und die Serien deiner Bibliothek, deren Synchro noch nicht komplett ist.

### Zuletzt gesehen

Mit einem Jellyfin-API-Schlüssel stehen unter *Fehlende Folgen* die Serien oben, die in den letzten 60 Tagen jemand gesehen hat, mit der Angabe, wie viele Folgen noch übrig sind. So lädst du zuerst nach, was gerade gebraucht wird.

Trag unter **Einstellungen → Erweitert** die Jellyfin-Adresse und den Schlüssel ein (in Jellyfin: *Dashboard → API-Schlüssel*). Plus liest damit nur und zeigt nicht, wer etwas gesehen hat. Zugeordnet wird über den Ordnernamen der Serie, er muss in beiden gleich sein.

### Tonsprache

<img src="../images/de/audio-language.webp" width="820">

Player wie Jellyfin wählen die Tonspur nach ihrer Sprachangabe. Fehlt sie, läuft einfach die erste Spur, und die App hält die Folge für nicht vorhanden. **Jetzt prüfen** sucht solche Dateien und schlägt eine Sprache vor, der Reihe nach aus: dem Download-Verlauf, der gesprochenen Sprache und dem Dateinamen. Was nicht eindeutig ist, steht als *unsicher* da und wartet auf deine Wahl.

- **Eintragen** schreibt die erkannte Sprache in die Dateien eines Titels, mit den Häkchen nimmst du mehrere. Über die Auswahl legst du die Sprache selbst fest, sie gilt dann für alle Dateien des Titels mit nur einer Tonspur.
- Bild und Ton bleiben unverändert. **Rückgängig** unter *Eingetragen* nimmt die Angabe wieder heraus.
- Dateien, die ein Torrent-Programm noch teilt (Hardlink) oder gerade geschrieben werden, bleiben unangetastet. Wurde eine Datei seit der Prüfung ersetzt, liest **Eintragen** sie zuerst neu ein.
- Eintragen geht bei MKV, MP4, M4V und AVI. **AVI** kann keine Sprache speichern und wird dabei zu MKV umgepackt: Bild und Ton werden unverändert übernommen, die AVI-Datei verschwindet erst, wenn die Kopie geprüft ist. *Rückgängig* nimmt die Sprache heraus, die Datei bleibt MKV.
- **MKV geht mit `mkvtoolnix` in Sekunden** (im Docker-Image enthalten). Ohne das Paket und bei MP4 wird die Datei einmal umkopiert.

Die Erkennung der gesprochenen Sprache ist ein Zusatz: `pip install "aniworld-plus[speech]"`. Sie läuft komplett auf deinem Gerät, nur das Sprachmodell (rund 75 MB) wird beim ersten Mal von Hugging Face geladen. Rechne mit einigen Sekunden je Datei. Im Docker-Image fehlt sie, weil ein nötiges Paket noch nicht für dessen Python-Version erschienen ist.

### Versetzter Ton

Hat eine Datei mehrere Sprachen, kann eine davon etwas zu spät oder zu früh laufen. Alle Sprachen teilen sich Musik und Geräusche. **Jetzt prüfen** vergleicht sie und listet Titel ab 0,15 Sekunden Versatz.

- **Korrigieren** verschiebt die Tonspur. Nichts wird neu umgewandelt, die Datei wird einmal umkopiert und danach noch einmal gemessen. Passt es dann nicht, bleibt das Original.
- **Welche Spur zum Bild passt, kann die App nicht messen.** Schau vorher kurz in beide hinein und wähl die falsche aus.
- **Rückgängig** unter *Korrigiert* schiebt sie wieder zurück.
- Muss eine Spur nach vorn, fällt der Moment vor dem Bildanfang weg. Mehr als eine halbe Sekunde hörbaren Ton opfert die App dafür nicht, dann bleibt die Datei unverändert.
- Sind zwei Spuren unterschiedlich geschnitten, hilft Verschieben nicht. Die App sagt das dazu und lässt die Datei in Ruhe.

Die Prüfung liest jede Datei mit mehreren Tonspuren, beim ersten Mal kann das Stunden dauern. Danach kommen nur neue und geänderte dran. Nötig sind das Zusatzpaket `align` und zum Korrigieren `mkvtoolnix`, geändert werden nur MKV-Dateien.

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
