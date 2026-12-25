# Notifications & integrations

[← Users & requests](10-users-requests.md) · **Deutsch:** [Benachrichtigungen](../de/06-notifications-integrations.md)

## Telegram

<img src="../images/en/settings-telegram.webp" width="560">

**Settings → Notifications → Telegram.** Plus writes to your phone when something waits for you or something new is out.

1. Open [@BotFather](https://t.me/BotFather) in Telegram, send `/newbot` and copy the token into **Bot token**.
2. Send your new bot any message and press **Find chat**. The chat ID fills itself in. For a group, add the bot to the group and write `/start` there.
3. Check the **address of this page**, the links in the messages use it.
4. **Save and send test**. No restart needed.

| Message | When |
| --- | --- |
| Captchas | A download waits for a captcha |
| Better versions | A better copy of a film is out or was swapped in |
| German dubs | Episodes are out in German or announced (watch list, library, calendar). The bell of a series turns its announcements off |
| New requests | A user asked for something |
| Finished downloads | The queue ran dry (off at first) |

There is one chat for the whole installation, messages use the language of the web UI. The token is kept in the `.env`, is not shown again after saving and is left out of the settings export.

**Find chat** does not work while another program reads the messages of the same bot (n8n, for example). Enter the chat ID by hand then, or create a bot just for Plus.

**Quiet hours:** messages still arrive in that time, but without a sound. The test message always rings.

A file with the lines `BOT_TOKEN=` and `CHAT_ID=` works as well, `ANIWORLD_TELEGRAM_ENV_FILE` points at it. Token and chat ID from the settings come first.

## Calendar subscription

On the **Calendar** page, **Add to my calendar** turns the dates of your own series into an address for your calendar app (Google Calendar needs one that can be reached from the internet). New dates appear by themselves.

- The device has to reach the server, so use your VPN when you are away.
- The address holds a secret key and works without signing in. **New address** makes the old one stop working, **Switch off** closes it.

## Webhook (Jellyfin, Plex, ntfy, Discord …)

**Settings → Notifications → Webhook.** Plus sends one request when the queue runs dry and at least one download finished – ideal to start a library scan.

Jellyfin example:

| Field | Value |
| --- | --- |
| URL | `http://jellyfin:8096/Library/Refresh` |
| Method | `POST` |
| Headers | `Authorization: MediaBrowser Token="YOUR_API_KEY"` |

Create the Jellyfin API key under *Dashboard → API Keys*. For Plex use `http://plex:32400/library/sections/all/refresh?X-Plex-Token=...` with `GET`. For ntfy or a Discord channel webhook, put the message into **Body**.

With **When → While loading** Plus reports the first finished episode at once, and then every 10, 30 or 60 minutes at most. That way you can start watching while the rest of the season is still loading.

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
