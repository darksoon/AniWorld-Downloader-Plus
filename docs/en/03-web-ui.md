# Web UI tour

[← First setup](02-first-setup.md) · **Deutsch:** [Rundgang](../de/03-web-ui.md)

## Home

<img src="../images/en/home.webp" width="820">

- **Search** across the site you pick below the field (AniWorld, SerienStream, MegaKino, FilmPalast, Filmo, Mediathek …). **Random** suggests a title.
- The **status line** under the search shows the queue (waiting, needs a look), whether downloads are paused and how much disk space is left. Tap it to open the queue.
- **Your library** shows titles you already have, with a badge when new episodes are available online.
- Further down: new this week, genres, and per-site rows.
- In **New Animes**, titles without episodes are marked **Announced** or with their start date (**From 10 Jan**). They come after the titles that are already out.

### Mediathek

**Mediathek** lists films, series, documentaries and concerts of the German-language public broadcasters: ARD, ZDF, ARTE, KiKA, ORF, SRF and the regional channels, free and legal. The list comes from [MediathekViewWeb](https://mediathekviewweb.de), the files straight from the broadcaster, mostly in Full HD.

- Series with numbered episodes appear as one series with seasons, everything else as a single film.
- Versions with audio description, sign language or in other languages and trailers are left out.
- Broadcasters take programmes down after a while. The download then says that it is no longer in the Mediathek.
- ORF and SRF release some programmes in their own country only.

### Internet Archive

**Archive** searches German videos that private people uploaded to [archive.org](https://archive.org): film classics, VHS recordings and rare episodes. The site is off at first, switch it on under **Settings → Sites**.

- An upload with one video is a film, one with several is a series. Often only a few episodes are there.
- Nobody checks the uploads. The search filters adult and extremist videos and shows nothing from 1933 to 1945, but it cannot catch everything.
- Whether an upload is free to use is up to you to check.

### Search results

<img src="../images/en/search.webp" width="820">

A small mark on a poster means you already have this title in a library.

## Download dialog

<img src="../images/en/download-dialog.webp" width="820">

- **Notify me when it is out in German** – the star puts the series on the [watch list](05-autosync-watchlist.md#watch-list).
- **Language / Provider** – what to download and from which hoster. The flags next to each episode show which languages exist online for it (🇩🇪 Dub, 🇯🇵🇩🇪 Sub, 🇯🇵🇬🇧 Sub).
- **Target** – the library the files go to (only shown when you have more than one).
- **Exclude from Auto-Sync** – Auto-Sync will never queue this series by itself.
- **Episodes** – tick single episodes, a whole season (**All**) or everything (**Select all**). Episodes already in the queue are marked and cannot be picked twice.
- Below the list you see **how much room** the selection will take, estimated from your earlier downloads. The line turns red when it does not fit.

## Queue

<img src="../images/en/queue.webp" width="820">

Grouped into **Downloading**, **Waiting**, **Needs a look** and **Done**.

- **Pause / Resume** the whole queue, or **Run now** to ignore the download window once.
- The **download window bar** shows when downloads are allowed.
- Per entry: progress, speed, hoster, current episode. The menu offers **Retry**, **Retry missing** (only the episodes that failed), **Cancel** and **Remove**.
- **Needs a look** collects entries with problems: a hoster that failed, a missing language, a captcha nobody solved.

### Second language

When you download an episode you already have in another language, it goes into the same file as a further audio track. The two versions often do not start at the same moment. The app therefore compares music and noises at eight spots and moves the new sound into place. If one version lacks a scene, your file stays as it is and the queue says *The audio does not fit the picture*.

This needs `numpy` (included in Docker and `aniworld-plus[all]`, otherwise `aniworld-plus[align]`). Without it, or when the comparison is not conclusive, only the length counts: at most 5 seconds difference.

### Captchas

AniWorld and SerienStream sometimes ask for a captcha. Plus then opens the page in its own browser and shows it live in the queue:

1. Click **Solve captcha** on the entry.
2. Solve it in the window that opens (tick the box, pick images …) and press **Done**.
3. The download continues by itself.

**Skip for now (park)** sets the episode aside so the rest of the queue keeps running; a parked episode starts again with **Solve** on its entry. If nobody reacts within the timeout, Plus parks it by itself. With Telegram set up you get a push with a link when a captcha waits. None comes while the queue page is open. If you do not react, it stays at one message until you solve one again, for six hours at most – see [Notifications](06-notifications-integrations.md#telegram).

Before a captcha opens, Plus checks whether another site has the same episode without one: AniWorld and SerienStream stand in for each other, then comes Moflix (German only, and only when switched on). The series must have the same IMDb ID and the file keeps its usual name. You can turn this off under **Settings → Downloads**.

**Parked episodes go on in portions.** After a break the sites usually hand out some episodes without a captcha. While the queue is empty, Plus therefore fetches what comes that way once an hour and stops as soon as the site asks for a captcha. If it gives nothing, the breaks get longer (up to six hours). The parked entry says when it goes on. Episodes from Auto-Sync and the watchlist park at once, without opening a captcha or sending a message. You can turn this off under **Settings → Downloads**.

Plus never solves captchas for you.

## History

<img src="../images/en/history.webp" width="820">

Every finished and failed episode with time, size, hoster and language. On top: statistics (today, this week, success rate, favourite hosters, disk usage). Failed rows show a short reason ("Hoster offline", "Language missing", "Video removed …"); click it for the full message. Several attempts of the same episode are combined into one row.

## Notifications (bell)

<img src="../images/en/bell.webp" width="820">

The bell collects what happened while you were away: finished and failed downloads, waiting captchas, finished library checks, watch-list hits, expired logins. **Retry** starts a failed download again right there. **Mark all as read** clears the badge.

## Keyboard

| Key | Action |
| --- | --- |
| `Ctrl + K` (`⌘ K`) | Jump to the search |
| `Esc` | Close dialogs |

## On the phone

| Home | Watch list | Library |
| --- | --- | --- |
| <img src="../images/en/mobile-home.webp" width="250"> | <img src="../images/en/mobile-watchlist.webp" width="250"> | <img src="../images/en/mobile-library.webp" width="250"> |

The tab bar at the bottom gives one-thumb access to Home, Library, Queue, History and Settings. In the browser menu choose **Add to Home Screen** to install Plus as an app with its own icon.

To reach Plus from outside your home network, use a VPN (WireGuard, Tailscale, NetBird …) or a reverse proxy with login – see [Troubleshooting](09-troubleshooting.md#reverse-proxy-and-other-host-names).

Next: **[Library & completeness check →](04-library.md)**
