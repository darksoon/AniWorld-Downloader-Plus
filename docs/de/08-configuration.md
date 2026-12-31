# Konfiguration

[← CLI](07-cli.md) · **English:** [Configuration](../en/08-configuration.md)

Alle Einstellungen stehen in **`~/.aniworld/.env`** (anderer Ordner: `ANIWORLD_INSTALL_FOLDER`). Die meisten lassen sich in der Weboberfläche unter **Einstellungen** ändern und werden sofort in die Datei geschrieben. Den Rest trägst du von Hand ein und startest Plus neu. Umgebungsvariablen des Prozesses (z. B. in Docker Compose) haben Vorrang vor der Datei.

```bash
aniworldplus config path            # wo die Datei liegt
aniworldplus config get ANIWORLD_LANGUAGE
aniworldplus config set ANIWORLD_MIN_FREE_GB 20
```

Schalter: `1` = an, `0` = aus. Geheimnisse (Tokens, Passwörter, API-Schlüssel) sind unten leer; `config show` blendet sie aus. Die Beschreibungen stammen aus der Vorlage im Code und sind deshalb auf Englisch.



## Speicher

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_DOWNLOAD_PATH` | `Downloads` | Relative paths are resolved from your home directory. The Docker image uses /app/Downloads. Keep Docker path overrides aligned with the volume mounts. |
| `ANIWORLD_INSTALL_FOLDER` | `.aniworld` | App data directory for the database, .env, and custom themes. |

## Befehle (aniworldplus queue / library / history …)

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_SERVER` | – | Web UI the commands talk to; empty = http://127.0.0.1:8080. |
| `ANIWORLD_API_KEY` | – | API key for that web UI when it has login enabled (sent as X-API-Key). |

## Weboberfläche

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_SETTINGS_SAVE` | `1` | Changes made in the web UI settings are written to this file right away (1). Set 0 to keep them only until the next restart. |
| `ANIWORLD_UI_LANGUAGE` | `en` | Interface language: en or de. |
| `ANIWORLD_UPDATE_CHECK` | `1` | Ask GitHub twice a day whether a new version is out (web UI only). |
| `ANIWORLD_ENABLE_LIBRARY` | `1` | Show the Library tab for browsing and deleting downloads. |
| `ANIWORLD_COMPLETENESS_CACHE_TTL` | `86400` | Library completeness check: how long (seconds) a series' online episode list is reused before it is fetched again. 0 disables the time limit; the folder->series match is always cached. Default 86400 (24h). |
| `ANIWORLD_COMPLETENESS_DAYS` | `7` | Days between two automatic checks of the whole library, at night when possible. Starts only after a first check by hand. 0 = only by hand. |
| `ANIWORLD_SHOW_ALL_LANGUAGES` | `0` | Offer all language presets in the download dialog regardless of the first episode. |

## Seiten in der Weboberfläche

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_ENABLE_ANIWORLD` | `1` | Toggles follow the tab order. Disabling a site hides its tab and rows. Keep at least one site enabled. |
| `ANIWORLD_ENABLE_STO` | `1` |  |
| `ANIWORLD_ENABLE_BURNINGSERIES` | `0` | BurningSeries and Kinox may require manual verification. |
| `ANIWORLD_ENABLE_MEGAKINO` | `1` |  |
| `ANIWORLD_ENABLE_MOFLIX` | `0` |  |
| `ANIWORLD_ENABLE_KINOX` | `0` |  |
| `ANIWORLD_ENABLE_FILMPALAST` | `1` |  |
| `ANIWORLD_ENABLE_FILMO` | `1` |  |
| `ANIWORLD_ENABLE_MEDIATHEK` | `1` | ARD, ZDF, ARTE, KiKA and the other public broadcasters. |
| `ANIWORLD_ENABLE_ARCHIVE` | `0` | Internet Archive. Uploads by private people, unchecked: off by default. |
| `ANIWORLD_ENABLE_HTV` | `0` | Adult sites are off by default. |
| `ANIWORLD_ENABLE_HENTAITV` | `0` |  |
| `ANIWORLD_ENABLE_HENTAIHAVEN` | `0` |  |
| `ANIWORLD_ENABLE_MANGAFIRE` | `0` | MangaFire changed its site in December 2026: search and downloads fail for now. |

## Seitenspezifisch

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_KINOX_DOMAIN` | – | Leave empty to use kinox.to. |
| `ANIWORLD_MANGAFIRE_FORMAT` | `jpg` | jpg downloads chapter images. cbz and epub prefer volumes with chapter fallback. EPUB requires the optional aniworld-plus[epub] extra. |

## Download-Vorgaben

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_LANGUAGE` | `German Dub` | German Dub, English Sub, German Sub, or English Dub. |
| `ANIWORLD_DISABLE_ENGLISH_SUB` | `0` | Hide English Sub choices and reject them in Web UI and API submissions. |
| `ANIWORLD_PROVIDER` | `VOE` | Preferred stream host, tried first when available. |
| `ANIWORLD_PROVIDER_FALLBACK_ORDER` | `VOE,Vidmoly,Vidoza,Doodstream` | Preferred fallback hosts, in order. Other available hosts can still be tried. |
| `ANIWORLD_HLS_CONCURRENCY` | `8` | Parallel segment downloads for HLS streams (VOE and others), from 1 to 32. 1 leaves every HLS download to FFmpeg, which reads one segment at a time. |

## Dateien und Ordner

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_NAMING_TEMPLATE` | `{title} ({year}) [imdbid-{imdbid}]/Season {season}/{title} S{season}E{episode}.mkv` | Relative output path. The extension selects the output container. Other placeholders include {resolution} and {language}. |
| `ANIWORLD_SEASON_EPISODE_NUMBERS` | `0` | Use each season's episode index for AniWorld and SerienStream filenames. |
| `ANIWORLD_LANG_SEPARATION` | `0` | Put Web UI queue downloads in language subfolders such as german-dub/. |
| `ANIWORLD_MOVIE_FOLDER` | `1` | Give movie downloads their own title folders on backends that support it. |
| `ANIWORLD_REUSE_EXISTING_FOLDER` | `0` | Write into a series folder that is already in the download path under a different name (e.g. one Sonarr or Jellyfin created) instead of creating a second "Title (Year) [imdbid-...]" folder next to it. Matches season folders too ("Season 1" vs "Season 01"). Only used when the template's own folder is not already present. Off by default. |
| `ANIWORLD_CHECK_FILE_HEALTH` | `1` | The library check also probes each video file (cached) and lists broken (unreadable, no sound, cut off) and duplicate files. 0 turns that off. |
| `ANIWORLD_MIN_FREE_GB` | `5` | The queue waits when the target disk has less than this many GB free (0 switches the check off). |
| `ANIWORLD_QUEUE_AUTO_RETRY` | `1` | Try failed downloads again after 3, 6 and 12 hours, when waiting can help. |
| `ANIWORLD_QUEUE_PORTIONS` | `1` | Load parked episodes bit by bit: once an hour what the site hands out without a captcha. Auto-Sync and watchlist downloads park without opening one. |
| `ANIWORLD_HEVC_STATS_FILE` | – | JSON with the totals of an external HEVC conversion job ({"files", "before_mb", "after_mb"}), shown on the History page. Empty = no tile. |
| `ANIWORLD_EPISODE_PADDING` | `3` | Digits of the episode number in new file names: 3 = S01E005 (default), 2 = S01E05 |
| `ANIWORLD_SEASON_FOLDER_PADDING` | `2` | Digits of the season number in a new season folder: 2 = "Season 01" (default), 1 = "Season 1" (Sonarr style). With ANIWORLD_REUSE_EXISTING_FOLDER the existing season folders of a series win. |
| `ANIWORLD_VIDEO_CODEC` | `copy` | copy keeps source streams. Software encoders: h264, h265, av1. Hardware encoders require compatible devices, drivers, and FFmpeg support. NVIDIA: h264_nvenc, hevc_nvenc. AMD: h264_amf, hevc_amf, av1_amf. Intel: h264_qsv, hevc_qsv, av1_qsv. |

## Auto-Sync für vorhandene Serien

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_ENABLE_AUTOSYNC` | `0` | Automatically queue missing AniWorld episodes on a schedule. |
| `ANIWORLD_AUTOSYNC_NEW_ONLY` | `0` | Queue only the newly announced episodes and leave earlier gaps alone. |
| `ANIWORLD_AUTOSYNC_BACKFILL` | `0` | Also fill the gaps the completeness check found in series without a new episode. Series switched off with the cloud in the library are left alone. |
| `ANIWORLD_UPGRADE_HOURS` | `6` | Hours between two checks for better versions. |
| `ANIWORLD_UPGRADE_AUTO` | `1` | Swap films taken in cinema quality as soon as the HD copy is out. The old file is only deleted once the new one plays. 0 only notifies. |
| `ANIWORLD_UPGRADE_DUB` | `1` | Look for the German dub of subtitled episodes. |
| `ANIWORLD_UPGRADE_LIBRARY` | `1` | Look for better copies of library films: cinema copies, broken files and anything below 1080p. |
| `ANIWORLD_UPGRADE_AUTO_ALL` | `0` | Swap library films and dubs without a click too, up to three per check. |
| `ANIWORLD_WATCHLIST_HOURS` | `4` | Stunden zwischen den Prüfungen der Merkliste (Serien, die auf die deutsche Synchro warten) |
| `ANIWORLD_AUTOSYNC_MODE` | `interval` | interval runs after the configured delay. cron runs at fixed local times. |
| `ANIWORLD_AUTOSYNC_INTERVAL` | `24h` | Examples: 6h, 90m, 1h30m. Bare numbers are hours. |
| `ANIWORLD_AUTOSYNC_CRON` | `0 3 * * *` | Five-field cron or plain language, such as "every day at 3am". |

## Reverse Proxy

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_WEB_BASE_URL` | – | Public origin for redirects, such as https://aniworld.example.com. |
| `ANIWORLD_WEB_TRUSTED_PROXY` | – | IP of the directly connected proxy for forwarded client IP and scheme headers. Use * only when the app can be reached exclusively through the proxy. |
| `ANIWORLD_WEB_ALLOWED_HOSTS` | – | Extra host names the web UI answers to, comma separated. Requests for any other name get 421 (protects against DNS rebinding). Always allowed: IP addresses, localhost, names without a dot and names ending in .lan, .local, .home.arpa or .internal, plus the host of ANIWORLD_WEB_BASE_URL. A leading "*." matches subdomains, such as *.example.com. "*" turns the check off. |
| `ANIWORLD_WEB_THREADS` | `16` | Worker threads of the web server (waitress). More threads load poster grids faster. |

## Anmeldung

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_WEB_AUTH` | `0` | Enable username/password login. Set both admin fields to create the first admin. |
| `ANIWORLD_WEB_ADMIN_USER` | – |  |
| `ANIWORLD_WEB_ADMIN_PASS` | – |  |
| `ANIWORLD_WEB_SESSION_DAYS` | `1` | So viele Tage hält eine Anmeldung ohne Besuch. |
| `ANIWORLD_REQUESTS` | `1` | Downloads normaler Benutzer brauchen eine Freigabe. `0`: Jeder Benutzer lädt direkt. |
| `ANIWORLD_REQUEST_LIMIT` | `0` | Anfragen pro Benutzer in 7 Tagen, `0` heißt unbegrenzt. |
| `ANIWORLD_REQUEST_FREE_EPISODES` | `0` | So viele Folgen lädt jeder Benutzer in 24 Stunden ohne Freigabe. `0`: alles braucht eine. |
| `ANIWORLD_JELLYFIN_URL` | – | Jellyfin-Server, dessen Konten sich anmelden dürfen. Leer heißt aus. |
| `ANIWORLD_JELLYFIN_ADMINS` | `1` | Jellyfin-Admins sind auch hier Admin. |
| `ANIWORLD_BACKUPS` | `7` | So viele tägliche Sicherungen bleiben im Ordner `backups` neben der Datenbank. `0` macht keine. |
| `ANIWORLD_JELLYFIN_API_KEY` | – | Jellyfin-API-Schlüssel. Zuletzt gesehene Serien stehen damit unter „Fehlende Folgen“ oben. |

Erklärt unter [Benutzer & Anfragen](10-users-requests.md).

## OIDC Single Sign-on

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_WEB_SSO` | `0` | Enable the SSO option alongside local authentication, or require SSO for login. |
| `ANIWORLD_WEB_FORCE_SSO` | `0` |  |
| `ANIWORLD_OIDC_ISSUER_URL` | – | Set the issuer URL, client ID, and client secret before enabling SSO. |
| `ANIWORLD_OIDC_CLIENT_ID` | – |  |
| `ANIWORLD_OIDC_CLIENT_SECRET` | – |  |
| `ANIWORLD_OIDC_DISPLAY_NAME` | `SSO` | Label shown on the login button. |
| `ANIWORLD_OIDC_ADMIN_SUBJECT` | – | Match the identity provider's subject to grant admin access. The username field is an alternative. Either configured field can match. |
| `ANIWORLD_OIDC_ADMIN_USER` | – |  |

## Discord-Bot

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_DISCORD_BOT_ENABLED` | `0` | Let users request downloads from Discord. Changes saved in the Web UI persist. |
| `ANIWORLD_DISCORD_TOKEN` | – |  |
| `ANIWORLD_DISCORD_OWNER_ID` | – | Discord user ID of the bot owner. |
| `ANIWORLD_DISCORD_MODE` | `standard` | standard asks the owner to approve requests. advanced queues them immediately. |
| `ANIWORLD_DISCORD_REQUEST_ROLE_ID` | – | Restrict requests to a role. Leave empty to allow everyone. |
| `ANIWORLD_DISCORD_GUILD_ID` | – | Register commands in a single server. Leave empty for global registration. |
| `ANIWORLD_DISCORD_LANGUAGE` | `en` | Bot language: en or de. |
| `ANIWORLD_DISCORD_ANNOUNCE_CHANNEL_ID` | – | Optional channel for completed-download announcements. |

## Webhook

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_WEBHOOK_URL` | – | Send a request when the Web UI queue drains after at least one success. Leave the URL empty to disable it. Changes saved in the Web UI persist. |
| `ANIWORLD_WEBHOOK_METHOD` | `POST` | POST, GET, PUT, or PATCH. |
| `ANIWORLD_WEBHOOK_HEADERS` | – | Use Name: value pairs separated by \|. |
| `ANIWORLD_WEBHOOK_BODY` | – | Optional request body. JSON objects and arrays get a JSON content type by default. |
| `ANIWORLD_WEBHOOK_EVERY_MINUTES` | `0` | Also send it while the queue is still loading, at most every 10, 30 or 60 minutes. 0 waits for the end. |

## Browser und Captcha

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_ANIWORLD_REMEMBER_TOKEN` | – | For the CLI or Web UI, sign in on aniworld.to and copy the remember_token cookie value. |
| `ANIWORLD_SERIENSTREAM_REMEMBER_TOKEN` | – | For the CLI or Web UI, sign in on serienstream.to and copy the remember_token cookie value. |
| `ANIWORLD_BROWSER_SESSION` | `0` | Local CLI only. Leave the site's token empty. Chromium opens the login page first. AniWorld and SerienStream save their logins in separate browser profiles. |
| `ANIWORLD_UBLOCK` | `0` | Load uBlock Origin Lite in the bundled Patchright Chromium. |
| `ANIWORLD_CAPTCHA_VISIBLE` | `auto` | auto shows the CLI verification window and uses the queue viewer in the Web UI. 1 shows Chromium. 0 keeps it off-screen. |
| `ANIWORLD_CAPTCHA_TIMEOUT` | – | Positive seconds. Leave empty to keep the flow's built-in timeout. |
| `ANIWORLD_CAPTCHA_MANUAL` | `0` | 1 leaves widgets and AniWorld or SerienStream player selection to you. With 0, the downloader tries to select the provider and language and complete verification. Embedded checks may still require your input in the browser or the Web UI queue. |
| `ANIWORLD_CAPTCHA_DEBUG_LOG` | `0` | Log browser console warnings, errors, and failed requests. |
| `ANIWORLD_CAPTCHA_WEB_TIMEOUT` | `30` | Max seconds a captcha outside a download may hold the browser (nobody can solve it there) |

## Telegram messages

| Setting | Default | What it does |
| --- | --- | --- |
| `ANIWORLD_TELEGRAM_BOT_TOKEN` | – | Easier on the settings page: Notifications, Telegram. Token of your bot (from @BotFather). Empty = no messages. |
| `ANIWORLD_TELEGRAM_CHAT_ID` | – | The chat the bot writes to. |
| `ANIWORLD_TELEGRAM_EVENTS` | `captcha,better,dub,requests` | What to report, separated by commas: captcha, better, dub, requests, done |
| `ANIWORLD_TELEGRAM_QUIET` | – | Ruhezeit wie `23:00-07:00`: Nachrichten kommen ohne Ton an. Leer = keine. |
| `ANIWORLD_TELEGRAM_ENV_FILE` | – | Instead of the two above: a file with BOT_TOKEN= and CHAT_ID= lines. |
| `ANIWORLD_PUBLIC_URL` | `http://localhost:8080` | Address you open the web UI with, for the links in the messages |

## Laufzeit und Diagnose

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_NO_AUTO_INSTALL` | `0` | Set to 1 to disable automatic downloads and installs of missing dependencies. |
| `ANIWORLD_DEBUG_MODE` | `0` | Enable detailed logging. |

## CLI-Menü und Suche

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_MENU_DOWNLOAD_ONLY` | `0` | Hide Watch and Syncplay in the terminal menu. The Docker image sets this to 1. |
| `ANIWORLD_NO_MENU` | `0` | Skip the terminal menu and supply URLs or an episode file. |
| `ANIWORLD_RANDOM_ANIME` | `0` | Pick a random anime from the selected search site. |
| `ANIWORLD_USE_STO_SEARCH` | `0` | Use SerienStream instead of AniWorld for interactive search. |

## CLI-Wiedergabe

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_ANISKIP` | `0` | Skip intros and outros when timestamps are available. |
| `ANIWORLD_KEEP_WATCHING` | `0` | Continue watching or syncing through the rest of the season. |
| `ANIWORLD_USE_IINA` | `1` | On macOS, use IINA for Watch. Set to 0 for mpv. Syncplay always uses mpv. |

## Syncplay

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `ANIWORLD_SYNCPLAY_HOST` | – | Leave empty to connect to syncplay.pl:8998. |
| `ANIWORLD_SYNCPLAY_ROOM` | – | Leave empty to derive a room name from the episode filename. |
| `ANIWORLD_SYNCPLAY_USERNAME` | – | Leave empty to use your system username. |
| `ANIWORLD_SYNCPLAY_PASSWORD` | – | Optional value used to derive the room name when no room is specified. |

Dieselbe Liste mit allen Kommentaren steht in [`src/aniworld_plus/.env.example`](../../src/aniworld_plus/.env.example).

Weiter: **[Probleme & FAQ →](09-troubleshooting.md)**
