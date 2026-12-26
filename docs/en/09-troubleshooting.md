# Troubleshooting & FAQ

[← Configuration](08-configuration.md) · **Deutsch:** [Probleme & FAQ](../de/09-troubleshooting.md)

**First step for almost everything:** `aniworldplus doctor`, then look at the reason in **History** (click the red text) or under **Needs a look** in the queue.

## Downloads

**"Hoster offline" / "Video removed" / 404**
The site still lists the episode, but the file at that hoster is gone. Plus tries the next hoster from the fallback order (Settings → Downloads). If every hoster for your language is broken, only the site can fix it: wait a few days and retry (Auto-Sync and the watch list try such episodes again on their next run), or download it in another language.

**"Language missing"**
The episode does not exist (yet) in the language you chose. The completeness check lists such episodes as *not out in … yet*. Star the series to get it automatically once the dub is out.

**A download sits at "waiting for captcha" but the window is empty**
The captcha has already timed out and the episode was parked. Press **Solve** on the parked entry – it starts again and opens the captcha – or set up Telegram so you are told in time.

**Downloads are slow**
Speed is set by the hoster. Try another hoster in the dialog; HLS hosters can use parallel segment downloads (`ANIWORLD_HLS_CONCURRENCY`). A VPN can be faster than the direct route.

**Nothing starts**
Check the status line on the home page: *Downloads paused* (press Resume), outside the download window (press Run now), or not enough free space (`ANIWORLD_MIN_FREE_GB`).

## Library

**A title shows "Not found online"**
The folder name did not match a series. Press **Match** on its row in the completeness report and pick the series. Folders with very generic names (e.g. "Season 1") cannot be matched.

**My Jellyfin library shows a new file late / not at all**
Set up the webhook (see [Integrations](06-notifications-integrations.md#webhook-jellyfin-plex-ntfy-discord-)). On network shares or pooled file systems, make sure the share reports changed modification times; otherwise media servers miss new files.

**No posters in the grid**
Plus shows `poster.jpg`/`folder.jpg` from the title folder. Without one it fetches the series poster after the first completeness check, in the background – reload the page a bit later.

**The library page is slow the first time**
The first scan reads every folder. After that the scan is cached per title and only repeated when the folder changes.

## Backup and restore

Plus backs itself up every day and after every update: queue, history, watch list, accounts, matches and settings. The newest 7 are in the folder `backups` next to the database (`ANIWORLD_BACKUPS`). Videos are not included.

Under **Settings → Advanced → Backup**:

- **Download** gives you a file for a move or for another place. Tokens are left out, the accounts with their scrambled passwords are in it.
- **Restore** works with a backup from the list or a file and takes effect **after a restart**. The present state is backed up first. What was still waiting for its download in the backup is not loaded again, and everybody signs in again. API keys you have deleted since then stay deleted. Until the restart, **Keep the present state** takes everything back.

The daily backups are on the same disk as the database. Only a copy somewhere else helps against a broken disk.

## Web UI and access

### Reverse proxy and other host names

If you open Plus via a domain or another host name (reverse proxy, VPN name), add it to `ANIWORLD_WEB_ALLOWED_HOSTS` (comma separated; names ending in `.lan`, `.local`, `.home.arpa`, `.internal` and IP addresses are always allowed). Behind a proxy also set:

- `ANIWORLD_WEB_TRUSTED_PROXY` – the **IP address of the proxy** (e.g. `172.18.0.2`), so Plus sees the real client IP and scheme. `*` only if Plus is reachable exclusively through the proxy.
- `ANIWORLD_WEB_BASE_URL` – the **full public address**, e.g. `https://aniworld.example.com`, used for redirects and links. A sub-path such as `/aniworld` is not supported; give Plus its own (sub)domain.

Never expose Plus to the internet without `--web-auth`.

**A theme hides the controls**
Open `/settings?nocss=1` and fix or remove the custom CSS.

**Forgot the admin password**
Another admin can set a new one in **Settings → User Management**. If you are the only admin: stop Plus, back up `~/.aniworld/aniworld.db`, remove the admin accounts with `sqlite3 ~/.aniworld/aniworld.db "DELETE FROM users WHERE role='admin'"` and start Plus again – the setup page appears and you create a new admin. Queue, history and library data stay.

## FAQ

**Can I use Plus and the original AniWorld-Downloader side by side?**
Yes, in separate environments (pipx or separate venvs) – see [Installation](01-installation.md#option-2-pipx-recommended-if-you-also-use-the-original). They share `~/.aniworld` unless you set `ANIWORLD_INSTALL_FOLDER`.

**Does Plus solve captchas automatically?**
No. It opens the page and shows it to you; you solve it.

**Where are my settings stored?**
`~/.aniworld/.env` (settings), `~/.aniworld/aniworld.db` (queue, history, library data). Back up that folder.

**How do I report a bug or ask for a feature?**
[Open an issue](https://github.com/darksoon/AniWorld-Downloader-Plus/issues). Add the output of `aniworldplus doctor` and, for a failed download, the reason from History.
