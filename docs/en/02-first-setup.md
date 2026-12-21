# First setup

[← Installation](01-installation.md) · **Deutsch:** [Einrichtung](../de/02-first-setup.md)

## 1. The first start

Without `--web-auth` the Web UI opens straight away – fine on your own PC. As soon as other devices can reach it (`--web-expose`, Docker, server), turn on login with `--web-auth` (or `ANIWORLD_WEB_AUTH=1`).

With login enabled, the first visit shows the **setup page**. It creates the administrator account:

| Empty | Filled in |
| --- | --- |
| <img src="../images/en/setup-1.webp" width="420"> | <img src="../images/en/setup-3.webp" width="420"> |

1. **Administrator account** – a user name (letters, digits, dots, hyphens, underscores).
2. **Password** – at least 8 characters, typed twice.
3. **Create account** – you are signed in and land on the home page.

Further users (with the role *user* or *admin*) are created later in **Settings → Advanced → User Management** (also in the account menu top right). Requests, approvals and signing in with Jellyfin are explained in [Users & requests](10-users-requests.md). Single sign-on with an OIDC provider (Authentik, Authelia, Keycloak, …) is described in [Configuration](08-configuration.md#login-and-single-sign-on).

## 2. Settings that matter on day one

Open **Settings** (gear icon). Changes are **saved right away** and written to `~/.aniworld/.env`, so they survive a restart.

### General – language and sites

<img src="../images/en/settings-general.webp" width="820">

- **Interface language** – English or German.
- **Sites** – switch off every site you do not use. Its tab disappears from the home page and the search gets faster. AniWorld and SerienStream are the two main sites.

### Downloads – where, when, how

<img src="../images/en/settings-downloads.webp" width="820">

- **Download location** – the folder new episodes and movies go to. The preview underneath shows exactly where an episode and a movie would end up.
- **Download window** – only download in a time range, e.g. at night. The queue collects everything during the day and starts at the beginning of the window.
- **Output format** – MKV (default) or MP4. MP4 plays on more devices, MKV keeps all audio and subtitle tracks.
- **Files and folders** – numbering per season, padding (`S01E005` vs `S01E05`, `Season 01` vs `Season 1`) and whether to reuse a series folder that Sonarr or Jellyfin already created.
- **Language and hoster** – preferred language (e.g. *German Dub*) and hoster (e.g. *VOE*), plus the fallback order if that hoster fails.

### Library – what Plus reads back

<img src="../images/en/settings-library.webp" width="820">

- **Enable Library** – shows the Library page.
- **Custom Paths** – add more folders (e.g. "Anime", "Series", "Movies: Action"). Each one can be picked as the target in the download dialog and is included in the completeness check.
- **Auto-Sync** – see [Auto-Sync & watch list](05-autosync-watchlist.md).

### Notifications

<img src="../images/en/settings-notifications.webp" width="820">

Webhook for Jellyfin/Plex/ntfy and the optional Discord bot. Telegram pushes are set up in the `.env` – see [Notifications & integrations](06-notifications-integrations.md).

### Advanced

<img src="../images/en/settings-advanced.webp" width="820">

API keys for scripts and the CLI, user management, exporting your settings, an IP check (handy with a VPN) and appearance (custom CSS, background shaders).

## 3. Optional: sign in to AniWorld / SerienStream

Some episodes only show up for logged-in users, and logged-in sessions see fewer captchas. Sign in on the site in your normal browser, copy the cookie **`remember_token`** and put it into the `.env`:

```ini
ANIWORLD_ANIWORLD_REMEMBER_TOKEN=...
ANIWORLD_SERIENSTREAM_REMEMBER_TOKEN=...
```

Treat these values like passwords. Plus warns you in the notifications if a token has expired.

## 4. Your first download

1. Type a title into the search field on the home page (or press **Ctrl + K** anywhere).
2. Click the result → the download dialog opens.
3. Choose language, hoster and target library, tick the episodes, press **Download**.
4. Watch the progress under **Queue**.

Details on every screen: **[Web UI tour →](03-web-ui.md)**
