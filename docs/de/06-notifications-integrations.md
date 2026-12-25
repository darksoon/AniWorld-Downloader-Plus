# Benachrichtigungen & Anbindungen

[← Benutzer & Anfragen](10-users-requests.md) · **English:** [Notifications & integrations](../en/06-notifications-integrations.md)

## Telegram

<img src="../images/de/settings-telegram.webp" width="560">

**Einstellungen → Benachrichtigungen → Telegram.** Plus schreibt dir aufs Handy, wenn etwas auf dich wartet oder es etwas Neues gibt.

1. Öffne [@BotFather](https://t.me/BotFather) in Telegram, schick ihm `/newbot` und kopier den Token in **Bot-Token**.
2. Schick deinem neuen Bot irgendeine Nachricht und drück **Chat finden**. Die Chat-ID trägt sich ein. Für eine Gruppe nimmst du den Bot in die Gruppe auf und schreibst dort `/start`.
3. Prüf die **Adresse dieser Seite**, sie steht in den Links der Meldungen.
4. **Speichern und Test senden**. Ein Neustart ist nicht nötig.

| Meldung | Wann |
| --- | --- |
| Captchas | Ein Download wartet auf ein Captcha |
| Bessere Versionen | Für einen Film gibt es eine bessere Fassung oder sie wurde getauscht |
| Deutsche Synchros | Folgen sind auf Deutsch erschienen oder angekündigt (Merkliste, Bibliothek, Kalender). Mit der Glocke an einer Serie schaltest du die Ankündigungen für diese Serie ab |
| Neue Anfragen | Ein Benutzer hat etwas angefragt |
| Fertige Downloads | Die Warteschlange ist leer gelaufen (anfangs aus) |

Es gibt einen Chat für die ganze Installation, die Meldungen kommen in der Sprache der Oberfläche. Der Token steht in der `.env`, wird nach dem Speichern nicht mehr angezeigt und fehlt im Export der Einstellungen.

**Chat finden** klappt nicht, wenn ein anderes Programm die Nachrichten desselben Bots liest (z. B. n8n). Trag die Chat-ID dann von Hand ein oder leg für Plus einen eigenen Bot an.

**Ruhezeit:** In dieser Zeit kommen Nachrichten an, aber ohne Ton. Die Testnachricht klingelt immer.

Statt über die Seite geht es auch mit einer Datei mit den Zeilen `BOT_TOKEN=` und `CHAT_ID=`, auf die `ANIWORLD_TELEGRAM_ENV_FILE` zeigt. Token und Chat-ID aus den Einstellungen haben Vorrang.

## Kalender-Abo

Auf der Seite **Kalender** macht **In meinen Kalender** aus den Terminen deiner eigenen Serien eine Adresse, die du in der Kalender-App abonnierst (Google Kalender braucht dafür eine Adresse, die aus dem Internet erreichbar ist). Neue Termine kommen von selbst dazu.

- Das Gerät muss den Server erreichen, unterwegs also über dein VPN.
- Die Adresse enthält einen geheimen Schlüssel und geht ohne Anmeldung. **Neue Adresse** macht die alte ungültig, **Abschalten** schließt sie ganz.

## Webhook (Jellyfin, Plex, ntfy, Discord …)

**Einstellungen → Benachrichtigungen → Webhook.** Plus schickt eine Anfrage, wenn die Warteschlange leer gelaufen ist und mindestens ein Download fertig wurde – ideal, um einen Bibliotheksscan anzustoßen.

Beispiel Jellyfin:

| Feld | Wert |
| --- | --- |
| URL | `http://jellyfin:8096/Library/Refresh` |
| Methode | `POST` |
| Header | `Authorization: MediaBrowser Token="DEIN_API_KEY"` |

Den Jellyfin-API-Schlüssel legst du unter *Dashboard → API-Schlüssel* an. Für Plex nimmst du `http://plex:32400/library/sections/all/refresh?X-Plex-Token=...` mit `GET`. Für ntfy oder einen Discord-Kanal-Webhook kommt die Nachricht in **Body**.

Mit **Wann → Auch beim Laden** meldet Plus schon die erste fertige Folge und danach höchstens alle 10, 30 oder 60 Minuten. So kannst du anfangen zu schauen, während der Rest der Staffel noch lädt.

**Speichern und Test senden** prüft das Ganze sofort. Header-Werte werden in der `.env` gespeichert und nach dem Speichern nicht mehr angezeigt.

## Discord-Bot für Wünsche

Lässt Leute auf einem Discord-Server Filme und Serien anfragen (Einstellungen → Benachrichtigungen → Discord Request Bot). Braucht das Extra `aniworld-plus[discord]` (in Docker enthalten).

- **Bot-Token / Owner-User-ID** – aus dem Discord-Entwicklerportal.
- **Modus** – *Standard*: Anfragen warten auf deine Freigabe. *Advanced*: Anfragen werden sofort eingereiht.
- **Rolle / Server-ID** – schränkt ein, wer anfragen darf.
- **Ankündigungskanal** – postet „jetzt verfügbar“, wenn ein Download fertig ist.

## API-Schlüssel

**Einstellungen → Erweitert → API-Schlüssel** legt Schlüssel für Skripte, die CLI auf einem anderen Rechner oder Werkzeuge wie Home Assistant an:

```bash
curl -H "X-API-Key: DEIN_KEY" http://localhost:8080/api/queue
```

Rechte: *Lesen*, *Lesen und Laden* oder *Vollzugriff*. Ein Schlüssel wird nur einmal angezeigt, direkt nach dem Anlegen. **Endpunkte und Beispiele** unter der Tabelle listet alle Endpunkte auf.

Ohne Anmeldung (`--web-auth`) ist die API für jeden offen, der die Seite erreicht – Schlüssel werden erst mit eingeschalteter Anmeldung erzwungen.

## Medienserver und Sonarr/Radarr

Plus legt Dateien so ab, wie diese Programme es erwarten (siehe [Bibliothek](04-library.md)). Zwei Tipps:

- Lass den Download-Ordner von Plus (oder eine weitere Bibliothek) auf denselben Ordner zeigen, den Jellyfin/Sonarr nutzen, und schalte **In vorhandenen Bibliotheksordner einsortieren** ein, damit Plus in die Ordner von Sonarr schreibt.
- Richte den Webhook oben ein, damit Jellyfin neue Dateien sofort einliest.

Weiter: **[CLI →](07-cli.md)**
