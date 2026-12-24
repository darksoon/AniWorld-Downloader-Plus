# Auto-Sync & Merkliste

[← Bibliothek](04-library.md) · **English:** [Auto-Sync & watch list](../en/05-autosync-watchlist.md)

## Auto-Sync

<img src="../images/de/autosync.webp" width="820">

Auto-Sync schaut nach Zeitplan in die Serien deiner Bibliothek und reiht neue Folgen in der Sprache deiner Kopie ein.

**Einschalten:** Einstellungen → Bibliothek → **Auto-Sync aktivieren**. In der Seitenleiste erscheint die Seite *Auto-Sync*.

- **Verfolgte Serien** – alle zugeordneten Serien deiner Bibliothek. Die Wolke pro Serie schaltet Auto-Sync dafür an oder aus (auch in der Bibliothek und im Prüfbericht).
- **Zeitplan** – feste Uhrzeiten (z. B. `04:00`), ein Abstand in Stunden oder ein Cron-Ausdruck.
- **Prüfen, was eingereiht würde** – ein Probelauf: zeigt, was der nächste Lauf einreihen würde, ohne etwas zu laden.
- **Jetzt ausführen** – startet sofort einen Lauf.

Optionen (Einstellungen → Bibliothek):

| Option | Wirkung |
| --- | --- |
| *Nur die neuen Folgen* | Nur Folgen einreihen, die seit dem letzten Lauf erschienen sind, nie ältere Lücken. |
| *Auch ältere Lücken füllen* | Auch ältere fehlende Folgen einreihen, die die Vollständigkeitsprüfung gefunden hat. Der erste Lauf kann viel einreihen. |

Auto-Sync muss die Sprache eines Ordners kennen. Es liest sie aus einer Beispieldatei (Sprache der Tonspur) oder aus Sprach-Unterordnern. Bei Ordnern mit gemischten Sprachen gilt nur die Sprache der Datei, die Plus angeschaut hat.

## Merkliste

<img src="../images/de/watchlist.webp" width="820">

Für Serien, die es noch nicht auf Deutsch gibt: Stern setzen, und Plus lädt sie, sobald die deutsche Synchro erscheint.

1. Such die Serie und öffne ihren Download-Dialog.
2. Klick auf **☆ Benachrichtigen, sobald es auf Deutsch kommt**.
3. Hast du mehrere Bibliotheken, wähl vorher im selben Dialog das Ziel – die Merkliste merkt es sich.

Was dann passiert:

- Alle 4 Stunden (`ANIWORLD_WATCHLIST_HOURS`) prüft Plus jede gemerkte Serie.
- Sobald es Folgen als **German Dub** gibt, bekommst du einen Telegram-Push und einen Eintrag in der Glocke, und die Folgen werden eingereiht.
- Spätere Folgen kommen genauso. Die Serie läuft also weiter ein, bis du den Stern entfernst.
- Folgen, die du schon mit Untertiteln hast, zählen nicht – die Merkliste wartet auf die Synchro.

Der Reiter **Wartet** auf der Seite [Verbessern](04-library.md#verbessern) zeigt alle gemerkten Serien mit Stand (*Wartet auf Deutsch*, *Auf Deutsch da · n eingereiht*, *Prüfung fehlgeschlagen*) und wann zuletzt geprüft wurde. **Jetzt prüfen** prüft sofort, **Entfernen** nimmt eine Serie von der Liste.

Willst du nicht so lange warten, setz dort den Haken **Solange mit Untertiteln**: Folgen ohne Synchro kommen dann erst einmal als *German Sub*, und die Synchro wird später nachgeladen.

Weiter: **[Benutzer & Anfragen →](10-users-requests.md)**
