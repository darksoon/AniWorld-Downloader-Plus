# Auto-Sync & watch list

[← Library](04-library.md) · **Deutsch:** [Auto-Sync & Merkliste](../de/05-autosync-watchlist.md)

## Auto-Sync

<img src="../images/en/autosync.webp" width="820">

Auto-Sync looks at the series in your library on a schedule and queues new episodes in the language of your copy.

**Turn it on:** Settings → Library → **Enable Auto-Sync**. An *Auto-Sync* page appears in the sidebar.

- **Followed series** – every matched series of your library. The cloud switch per series turns Auto-Sync on or off for it (also available in the library and the completeness report).
- **Schedule** – fixed times (e.g. `04:00`), an interval in hours, or a cron expression.
- **Check what would be queued** – a dry run: shows what the next run would add, without downloading anything.
- **Run now** – starts a run immediately.

Options (Settings → Library):

| Option | Effect |
| --- | --- |
| *Only the new episodes* | Queue only episodes that came out since the last run, never older gaps. |
| *Also fill older gaps* | Also queue older missing episodes the completeness check found. The first run can queue a lot. |

Auto-Sync needs to know the language of a folder. It reads it from a sample file (audio track language) or from language subfolders. Folders with mixed languages only get the language of the file Plus looked at.

## Watch list

<img src="../images/en/watchlist.webp" width="820">

For series that are not out in German yet: star them, and Plus downloads them the moment the German dub appears.

1. Search the series and open its download dialog.
2. Click **☆ Notify me when it is out in German**.
3. Choose the target library in the same dialog beforehand if you have several – the watch list remembers it.

What happens next:

- Every 4 hours (`ANIWORLD_WATCHLIST_HOURS`) Plus checks each starred series.
- As soon as episodes exist as **German Dub**, you get a Telegram push and an entry in the bell, and the episodes are queued.
- Later episodes are picked up the same way, so the series keeps coming in until you remove the star.
- Episodes you already have with subtitles do not count – the watch list waits for the dub.

The **Waiting** tab of the [Improve](04-library.md#improve) page shows every starred series with its state (*Waiting for German*, *Out in German · n queued*, *Check failed*) and when it was last checked. **Check now** runs a check immediately, **Remove** takes a series off the list.

If you do not want to wait that long, tick **Subtitles until then**: episodes without a dub are loaded as *German Sub* for now, and the dub is added later.

Next: **[Users & requests →](10-users-requests.md)**
