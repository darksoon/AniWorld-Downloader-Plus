# Notifications & integrations

[← Auto-Sync & watch list](05-autosync-watchlist.md) · **Deutsch:** [Benachrichtigungen](../de/06-notifications-integrations.md)

## Telegram

Plus sends a push when a captcha waits for you, when a watch-list series is out in German, and (with the bell switch on a series) when its new episodes are in.

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Send your bot any message, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`.
3. Write both into a small file, e.g. `~/.aniworld/telegram.env`:

   ```ini
   BOT_TOKEN=123456:ABC...
   CHAT_ID=123456789
   ```

4. Point Plus at it in `~/.aniworld/.env` and set the address you open Plus with, so the push contains a working link:

   ```ini
   ANIWORLD_TELEGRAM_ENV_FILE=/home/me/.aniworld/telegram.env
   ANIWORLD_PUBLIC_URL=http://192.168.1.10:8080
   ```

5. Restart Plus.

The file is kept separate so the token never ends up in exports of your settings.

## Webhook (Jellyfin, Plex, ntfy, Discord …)

**Settings → Notifications → Webhook.** Plus sends one request when the queue runs dry and at least one download finished – ideal to start a library scan.

Jellyfin example:

| Field | Value |
| --- | --- |
| URL | `http://jellyfin:8096/Library/Refresh` |
| Method | `POST` |
| Headers | `Authorization: MediaBrowser Token="YOUR_API_KEY"` |

Create the Jellyfin API key under *Dashboard → API Keys*. For Plex use `http://plex:32400/library/sections/all/refresh?X-Plex-Token=...` with `GET`. For ntfy or a Discord channel webhook, put the message into **Body**.

**Save and send test** checks the setup right away. Header values are stored in the `.env` and not shown again after saving.

## Discord request bot

Lets people request movies and series from a Discord server (Settings → Notifications → Discord Request Bot). Needs the extra `aniworld-plus[discord]` (included in Docker).

- **Bot token / owner user ID** – from the Discord developer portal.
- **Mode** – *Standard*: requests wait for your approval. *Advanced*: requests are queued right away.
- **Request role / server ID** – limit who may request.
- **Announce channel** – posts "now available" when a download finishes.

## API keys

**Settings → Advanced → API keys** creates keys for scripts, the CLI from another machine, or tools like Home Assistant:

```bash
curl -H "X-API-Key: YOUR_KEY" http://localhost:8080/api/queue
```

Permissions: *read*, *read and download*, or *full access*. Keys are shown only once, right after creating them. **Endpoints and examples** below the table lists every endpoint.

Without login (`--web-auth`) the API is open to anyone who can reach the page – keys are only enforced once login is on.

## Media servers and Sonarr/Radarr

Plus writes files in the layout these tools expect (see [Library](04-library.md)). Two tips:

- Point the Plus download folder (or an extra library) at the same folder Jellyfin/Sonarr use, and switch on **Add to an existing library folder** so Plus writes into the folders Sonarr created.
- Use the webhook above so Jellyfin picks up new files at once.

Next: **[CLI →](07-cli.md)**
