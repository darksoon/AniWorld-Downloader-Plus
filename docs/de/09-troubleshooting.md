# Probleme & FAQ

[← Konfiguration](08-configuration.md) · **English:** [Troubleshooting & FAQ](../en/09-troubleshooting.md)

**Erster Schritt bei fast allem:** `aniworldplus doctor`, dann den Grund im **Verlauf** ansehen (auf den roten Text klicken) oder in der Warteschlange unter **Braucht einen Blick**.

## Downloads

**„Hoster offline“ / „Video entfernt“ / 404**
Die Seite listet die Folge noch, aber beim Hoster ist die Datei weg. Plus versucht den nächsten Hoster aus der Reihenfolge (Einstellungen → Downloads). Sind alle Hoster für deine Sprache kaputt, kann nur die Seite das beheben: Warte ein paar Tage und versuch es erneut (Auto-Sync und Merkliste probieren solche Folgen beim nächsten Lauf wieder), oder lade sie in einer anderen Sprache.

**„Sprache fehlt“**
Die Folge gibt es (noch) nicht in der gewählten Sprache. Die Vollständigkeitsprüfung führt solche Folgen als *noch nicht auf …*. Setz einen Stern, dann kommt die Folge automatisch, sobald die Synchro da ist.

**Ein Download steht auf „wartet auf Captcha“, aber das Fenster ist leer**
Das Captcha ist schon abgelaufen und die Folge wurde geparkt. Drück am geparkten Eintrag auf **Lösen** – er startet neu und öffnet das Captcha –, oder richte Telegram ein, damit du rechtzeitig Bescheid bekommst.

**Downloads sind langsam**
Die Geschwindigkeit bestimmt der Hoster. Probier im Dialog einen anderen; HLS-Hoster können Segmente parallel laden (`ANIWORLD_HLS_CONCURRENCY`). Über ein VPN kann es schneller sein als direkt.

**Nichts startet**
Schau in die Statuszeile auf der Startseite: *Downloads pausiert* (Fortsetzen drücken), außerhalb des Zeitfensters (Jetzt ausführen drücken) oder zu wenig freier Platz (`ANIWORLD_MIN_FREE_GB`).

## Bibliothek

**Ein Titel zeigt „Online nicht gefunden“**
Der Ordnername passt zu keiner Serie. Drück im Prüfbericht an seiner Zeile auf **Zuordnen** und wähl die Serie. Ordner mit sehr allgemeinen Namen (z. B. „Season 1“) lassen sich nicht zuordnen.

**Jellyfin zeigt eine neue Datei spät oder gar nicht**
Richte den Webhook ein (siehe [Anbindungen](06-notifications-integrations.md#webhook-jellyfin-plex-ntfy-discord-)). Bei Netzwerkfreigaben oder zusammengelegten Dateisystemen (mergerfs & Co.) muss die Freigabe geänderte Änderungszeiten weitergeben, sonst übersehen Medienserver neue Dateien.

**Keine Poster im Raster**
Plus zeigt `poster.jpg`/`folder.jpg` aus dem Titelordner. Ohne Datei holt es nach der ersten Vollständigkeitsprüfung das Poster der Serie im Hintergrund – lade die Seite etwas später neu.

**Die Bibliothek lädt beim ersten Mal langsam**
Der erste Scan liest jeden Ordner. Danach ist der Scan pro Titel zwischengespeichert und wird nur wiederholt, wenn sich der Ordner ändert.

## Sichern und wiederherstellen

Plus sichert sich jeden Tag und nach jedem Update selbst: Warteschlange, Verlauf, Merkliste, Konten, Zuordnungen und Einstellungen. Die neuesten 7 liegen im Ordner `backups` neben der Datenbank (`ANIWORLD_BACKUPS`). Videos sind nicht dabei.

Unter **Einstellungen → Erweitert → Sicherung**:

- **Herunterladen** gibt dir eine Datei für einen Umzug oder einen anderen Ort. Tokens fehlen darin, die Konten mit verschlüsselten Passwörtern sind drin.
- **Wiederherstellen** geht mit einer Sicherung aus der Liste oder einer Datei und gilt **nach einem Neustart**. Der jetzige Stand wird vorher gesichert. Was in der Sicherung noch auf den Download wartete, wird nicht noch einmal geladen, und alle melden sich neu an. API-Schlüssel, die du seitdem gelöscht hast, bleiben gelöscht. Bis zum Neustart nimmt **Doch beim jetzigen Stand bleiben** alles zurück.

Die täglichen Sicherungen liegen auf derselben Platte wie die Datenbank. Gegen einen Plattenausfall hilft nur eine Kopie woanders.

## Weboberfläche und Zugriff

### Reverse Proxy und andere Hostnamen

Öffnest du Plus über eine Domain oder einen anderen Hostnamen (Reverse Proxy, VPN-Name), trag ihn in `ANIWORLD_WEB_ALLOWED_HOSTS` ein (mehrere mit Komma; Namen auf `.lan`, `.local`, `.home.arpa`, `.internal` und IP-Adressen sind immer erlaubt). Hinter einem Proxy zusätzlich:

- `ANIWORLD_WEB_TRUSTED_PROXY` – die **IP-Adresse des Proxys** (z. B. `172.18.0.2`), damit Plus die echte Client-IP und das Schema sieht. `*` nur, wenn Plus ausschließlich über den Proxy erreichbar ist.
- `ANIWORLD_WEB_BASE_URL` – die **vollständige öffentliche Adresse**, z. B. `https://aniworld.example.com`, für Weiterleitungen und Links. Ein Unterpfad wie `/aniworld` wird nicht unterstützt; gib Plus eine eigene (Sub-)Domain.

Stell Plus nie ohne `--web-auth` ins Internet.

**Ein Theme versteckt die Bedienelemente**
Öffne `/settings?nocss=1` und korrigier oder entfern das eigene CSS.

**Admin-Passwort vergessen**
Ein anderer Admin kann unter **Einstellungen → Benutzerverwaltung** ein neues setzen. Bist du der einzige Admin: Plus stoppen, `~/.aniworld/aniworld.db` sichern, die Admin-Konten mit `sqlite3 ~/.aniworld/aniworld.db "DELETE FROM users WHERE role='admin'"` entfernen und Plus wieder starten – die Einrichtungsseite erscheint und du legst einen neuen Admin an. Warteschlange, Verlauf und Bibliotheksdaten bleiben.

## FAQ

**Kann ich Plus und den Original-AniWorld-Downloader gleichzeitig nutzen?**
Ja, in getrennten Umgebungen (pipx oder eigene venvs) – siehe [Installation](01-installation.md#weg-2-pipx-empfohlen-wenn-du-auch-das-original-nutzt). Beide nutzen `~/.aniworld`, außer du setzt `ANIWORLD_INSTALL_FOLDER`.

**Löst Plus Captchas automatisch?**
Nein. Es öffnet die Seite und zeigt sie dir; lösen musst du sie.

**Wo liegen meine Einstellungen?**
`~/.aniworld/.env` (Einstellungen), `~/.aniworld/aniworld.db` (Warteschlange, Verlauf, Bibliotheksdaten). Sichere diesen Ordner.

**Wie melde ich einen Fehler oder wünsche mir etwas?**
[Issue aufmachen](https://github.com/darksoon/AniWorld-Downloader-Plus/issues). Häng die Ausgabe von `aniworldplus doctor` an und bei einem fehlgeschlagenen Download den Grund aus dem Verlauf.
