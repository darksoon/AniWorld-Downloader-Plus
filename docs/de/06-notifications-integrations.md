# Benachrichtigungen & Anbindungen

[← Auto-Sync & Merkliste](05-autosync-watchlist.md) · **English:** [Notifications & integrations](../en/06-notifications-integrations.md)

## Telegram

Plus schickt einen Push, wenn ein Captcha auf dich wartet, wenn eine Serie der Merkliste auf Deutsch da ist und (mit eingeschalteter Glocke an der Serie) wenn neue Folgen angekommen sind.

1. Leg mit [@BotFather](https://t.me/BotFather) einen Bot an und kopier den Token.
2. Schick deinem Bot irgendeine Nachricht, öffne `https://api.telegram.org/bot<TOKEN>/getUpdates` und kopier `chat.id`.
3. Schreib beides in eine kleine Datei, z. B. `~/.aniworld/telegram.env`:

   ```ini
   BOT_TOKEN=123456:ABC...
   CHAT_ID=123456789
   ```

4. Verweis in `~/.aniworld/.env` darauf und trag die Adresse ein, unter der du Plus öffnest, damit der Link im Push funktioniert:

   ```ini
   ANIWORLD_TELEGRAM_ENV_FILE=/home/ich/.aniworld/telegram.env
   ANIWORLD_PUBLIC_URL=http://192.168.1.10:8080
   ```

5. Plus neu starten.

Die eigene Datei sorgt dafür, dass der Token nie in einem Export deiner Einstellungen landet.

## Webhook (Jellyfin, Plex, ntfy, Discord …)

**Einstellungen → Benachrichtigungen → Webhook.** Plus schickt eine Anfrage, wenn die Warteschlange leer gelaufen ist und mindestens ein Download fertig wurde – ideal, um einen Bibliotheksscan anzustoßen.

Beispiel Jellyfin:

| Feld | Wert |
| --- | --- |
| URL | `http://jellyfin:8096/Library/Refresh` |
| Methode | `POST` |
| Header | `Authorization: MediaBrowser Token="DEIN_API_KEY"` |

Den Jellyfin-API-Schlüssel legst du unter *Dashboard → API-Schlüssel* an. Für Plex nimmst du `http://plex:32400/library/sections/all/refresh?X-Plex-Token=...` mit `GET`. Für ntfy oder einen Discord-Kanal-Webhook kommt die Nachricht in **Body**.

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
