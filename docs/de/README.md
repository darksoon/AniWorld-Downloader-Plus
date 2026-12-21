# AniWorld-Downloader Plus – Übersicht

**English:** [English overview](../en/README.md)

AniWorld-Downloader Plus lädt Anime, Serien und Filme herunter. Du suchst auf den unterstützten Seiten, wählst Folgen aus, und Plus legt sie in einer sauberen Ordnerstruktur ab, die Jellyfin, Plex, Sonarr und Radarr verstehen. Darüber hinaus hält Plus deine Bibliothek vollständig: Es prüft, welche Folgen dir fehlen, holt neue Folgen nach Zeitplan, wartet bei gemerkten Serien auf die deutsche Synchro und sagt dir Bescheid, wenn etwas deine Aufmerksamkeit braucht.

<p align="center"><img src="../images/de/home.webp" alt="Startseite" width="820"></p>

## Seiten

1. **[Installation](01-installation.md)** – pip, pipx, Docker, Updates, Betrieb neben dem Original.
2. **[Einrichtung](02-first-setup.md)** – der erste Start, Konten, Download-Ordner, Sprachen, die wichtigen Einstellungen.
3. **[Rundgang Weboberfläche](03-web-ui.md)** – Suche, Download-Dialog, Warteschlange, Captchas, Verlauf, Glocke, Handy.
4. **[Bibliothek & Vollständigkeit](04-library.md)** – wie Ordner gelesen werden, was „fehlt“ bedeutet, kaputte Dateien, Zuordnung von Hand.
5. **[Auto-Sync & Merkliste](05-autosync-watchlist.md)** – neue Folgen nach Zeitplan, Serien, die auf die deutsche Synchro warten.
6. **[Benutzer & Anfragen](10-users-requests.md)** – freiwillig: Konten, Anmeldung mit Jellyfin, Downloads freigeben.
7. **[Benachrichtigungen & Anbindungen](06-notifications-integrations.md)** – Telegram, Jellyfin/Plex-Webhook, Discord-Bot, API-Schlüssel.
8. **[CLI](07-cli.md)** – der Befehl `aniworldplus` und seine Unterbefehle.
9. **[Konfiguration](08-configuration.md)** – alle Einstellungen in `~/.aniworld/.env`.
10. **[Probleme & FAQ](09-troubleshooting.md)** – Captchas, Hoster, Sprachen, Reverse Proxy.

## In einer Minute

```bash
python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
aniworldplus -w
```

Öffne <http://localhost:8080>, such eine Serie, hak die Folgen an und drück **Herunterladen**. Die Dateien landen in `~/Downloads`, außer du wählst unter **Einstellungen → Downloads** einen anderen Ordner.

## Begriffe

| Begriff | Bedeutung |
| --- | --- |
| **Seite** | Wo Titel aufgelistet sind, z. B. AniWorld oder SerienStream. |
| **Hoster** | Wo die Videodatei tatsächlich liegt, z. B. VOE, Filemoon, Doodstream. Eine Seite bietet pro Folge mehrere Hoster an. |
| **Sprache** | German Dub, German Sub, English Sub … Jede Folge kann es in mehreren geben. |
| **Bibliothek** | Ein oder mehrere Download-Ordner, die Plus wieder einliest, um zu sehen, was du schon hast. |
| **Vollständigkeitsprüfung** | Vergleicht deine Bibliothek mit den Folgenlisten online. |
| **Auto-Sync** | Regelmäßiger Lauf, der neue Folgen deiner Serien einreiht. |
| **Merkliste** | Serien mit Stern; sie werden geladen, sobald es sie auf Deutsch gibt. |
| **Geparkt** | Eine zurückgestellte Folge (z. B. ein ungelöstes Captcha), damit der Rest der Warteschlange weiterläuft. |

> Plus ist ein Fork von [AniWorld-Downloader](https://github.com/phoenixthrush/AniWorld-Downloader). Was dort geht, geht hier auch; dieses Wiki zeigt, wie man das Ganze im Alltag nutzt.
