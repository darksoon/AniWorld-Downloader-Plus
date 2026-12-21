# Einrichtung

[← Installation](01-installation.md) · **English:** [First setup](../en/02-first-setup.md)

## 1. Der erste Start

Ohne `--web-auth` öffnet sich die Weboberfläche direkt – auf dem eigenen PC passt das. Sobald andere Geräte drankommen (`--web-expose`, Docker, Server), schalte die Anmeldung mit `--web-auth` (oder `ANIWORLD_WEB_AUTH=1`) ein.

Mit Anmeldung zeigt der erste Aufruf die **Einrichtungsseite**. Dort legst du das Administratorkonto an:

| Leer | Ausgefüllt |
| --- | --- |
| <img src="../images/de/setup-1.webp" width="420"> | <img src="../images/de/setup-3.webp" width="420"> |

1. **Administratorkonto** – ein Benutzername (Buchstaben, Ziffern, Punkte, Binde- und Unterstriche).
2. **Passwort** – mindestens 8 Zeichen, zweimal eingeben.
3. **Konto anlegen** – du bist angemeldet und landest auf der Startseite.

Weitere Benutzer (Rolle *Benutzer* oder *Admin*) legst du später unter **Einstellungen → Erweitert → Benutzerverwaltung** an (auch über das Kontomenü oben rechts). Wie Anfragen, Freigaben und die Anmeldung mit Jellyfin gehen, steht unter [Benutzer & Anfragen](10-users-requests.md). Anmeldung über einen OIDC-Anbieter (Authentik, Authelia, Keycloak …) steht in der [Konfiguration](08-configuration.md#oidc-single-sign-on).

## 2. Die wichtigen Einstellungen

Öffne **Einstellungen** (Zahnrad). Änderungen werden **sofort gespeichert** und in `~/.aniworld/.env` geschrieben, sie überleben also einen Neustart.

### Allgemein – Sprache und Seiten

<img src="../images/de/settings-general.webp" width="820">

- **Sprache der Oberfläche** – Deutsch oder Englisch.
- **Seiten** – schalte alle Seiten ab, die du nicht nutzt. Ihr Reiter verschwindet von der Startseite und die Suche wird schneller. AniWorld und SerienStream sind die beiden Hauptseiten.

### Downloads – wohin, wann, wie

<img src="../images/de/settings-downloads.webp" width="820">

- **Speicherort** – der Ordner für neue Folgen und Filme. Die Vorschau darunter zeigt genau, wo eine Folge und ein Film landen würden.
- **Download-Zeitfenster** – nur in einem Zeitraum laden, z. B. nachts. Tagsüber sammelt die Warteschlange alles und startet mit Beginn des Fensters.
- **Ausgabeformat** – MKV (Standard) oder MP4. MP4 läuft auf mehr Geräten, MKV behält alle Ton- und Untertitelspuren.
- **Dateien und Ordner** – Nummerierung pro Staffel, Stellen (`S01E005` oder `S01E05`, `Season 01` oder `Season 1`) und ob ein Serienordner, den Sonarr oder Jellyfin schon angelegt haben, weiterbenutzt wird.
- **Sprache und Hoster** – bevorzugte Sprache (z. B. *German Dub*) und Hoster (z. B. *VOE*), dazu die Reihenfolge, falls der Hoster ausfällt.

### Bibliothek – was Plus wieder einliest

<img src="../images/de/settings-library.webp" width="820">

- **Bibliothek aktivieren** – blendet die Seite Bibliothek ein.
- **Eigene Pfade** – zusätzliche Ordner (z. B. „Anime“, „Serien“, „Filme: Action“). Jeder lässt sich im Download-Dialog als Ziel wählen und wird bei der Vollständigkeitsprüfung mitgeprüft.
- **Auto-Sync** – siehe [Auto-Sync & Merkliste](05-autosync-watchlist.md).

### Benachrichtigungen

<img src="../images/de/settings-notifications.webp" width="820">

Webhook für Jellyfin/Plex/ntfy und der optionale Discord-Bot. Telegram-Pushes richtest du in der `.env` ein – siehe [Benachrichtigungen & Anbindungen](06-notifications-integrations.md).

### Erweitert

<img src="../images/de/settings-advanced.webp" width="820">

API-Schlüssel für Skripte und die CLI, Benutzerverwaltung, Einstellungen exportieren, IP-Check (praktisch mit VPN) und Aussehen (eigenes CSS, Hintergrund-Shader).

## 3. Optional: bei AniWorld / SerienStream anmelden

Manche Folgen sieht man nur angemeldet, und angemeldet kommen weniger Captchas. Melde dich in deinem normalen Browser auf der Seite an, kopier das Cookie **`remember_token`** und trag es in die `.env` ein:

```ini
ANIWORLD_ANIWORLD_REMEMBER_TOKEN=...
ANIWORLD_SERIENSTREAM_REMEMBER_TOKEN=...
```

Behandle die Werte wie Passwörter. Läuft ein Token ab, meldet Plus das in der Glocke.

## 4. Dein erster Download

1. Gib auf der Startseite einen Titel ins Suchfeld ein (oder drück überall **Strg + K**).
2. Klick auf das Ergebnis → der Download-Dialog öffnet sich.
3. Wähl Sprache, Hoster und Ziel-Bibliothek, hak die Folgen an, drück **Herunterladen**.
4. Den Fortschritt siehst du unter **Warteschlange**.

Alle Seiten im Detail: **[Rundgang →](03-web-ui.md)**
