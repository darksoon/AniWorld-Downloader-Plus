# Library & completeness check

[← Web UI tour](03-web-ui.md) · **Deutsch:** [Bibliothek](../de/04-library.md)

## How Plus reads your folders

Plus expects the layout media servers use:

```
Downloads/
└── Frieren - Beyond Journey's End (2023) [imdbid-tt22248376]/
    ├── poster.jpg                      (optional, from Jellyfin/Sonarr)
    ├── Season 01/
    │   ├── Frieren - Beyond Journey's End S01E001.mkv
    │   └── ...
    └── Season 00/                      (specials, OVAs)
```

- Episodes are recognised by `S01E001`, `S1E1`, `1x01` and similar patterns.
- Existing libraries from Sonarr or Jellyfin work as they are; with **Add to an existing library folder** (Settings → Downloads) new episodes go into the folder that is already there instead of a second one.
- Language subfolders (`german-dub/`, `german-sub/` …) are supported when **language separation** is switched on.

## Library page

### Grid

<img src="../images/en/library-grid.webp" width="820">

- One card per title with its poster and a bar. Only titles that need something carry a label (*n missing*, *broken file*, *Dub pending*).
- **Tiles** at the top: *All*, *Episodes missing* and *Dub pending* filter the list, *Better version* leads to the [Improve](#improve) page.
- **Posters:** the `poster.jpg` / `folder.jpg` inside the folder. If there is none, Plus uses the poster of the matched series from the site (after the first completeness check, fetched in the background).
- **Filter** opens all other filters (several at once work, too), the sort order, the view and the choice of which library to check.
- **Refresh** re-reads the folders. Plus caches the folder scan and only reads a title again when something in its folder changed, so coming back to the page is instant.

### One series beside the list

<img src="../images/en/library-series.webp" width="820">

A click on a checked series opens it beside the list, on a phone as a sheet from below: every season with a bar and its episodes. **Load n missing** queues all that is missing. Tap episodes first to load only those. Dashed ones are films and specials, they are only loaded when tapped. **All about the series** leads to the series page with matching, file problems and ignoring.

### List / folder view

<img src="../images/en/library-list.webp" width="820">

The folder tree, with the same filters. Click a title for its series page.

## Improve

<img src="../images/en/improve.webp" width="820">

The **Improve** page (sidebar, admins only) gathers what your collection still needs:

- **Missing episodes** – every series with gaps. **Load** takes one series, the ticks load several at once. Queueing goes on on the server, even when you close the page.
- **Better versions** – films with a better copy, *Now* and *New* side by side. What gets better is green. **Swap now** takes one film, **Swap all** takes all of them. The old file stays until the new one plays.
- **Audio tracks** – files whose audio track [does not name its language](#audio-language) or whose languages run [out of time](#tracks-out-of-time).
- **Waiting** – the [watch list](05-autosync-watchlist.md#watch-list) and the series of your library whose dub is not complete yet.

### Watched lately

With a Jellyfin API key the series somebody watched within the last 60 days come first under *Missing episodes*, with the number of episodes left. That way you first load what is needed right now.

Enter the Jellyfin address and the key under **Settings → Advanced** (in Jellyfin: *Dashboard → API Keys*). Plus only reads with it and does not show who watched something. Titles are matched by the name of the series folder, which has to be the same in both.

### Audio language

<img src="../images/en/audio-language.webp" width="820">

Players such as Jellyfin pick the audio by its language tag. Without one the first track plays, and the app takes the episode for missing. **Check now** looks for such files and suggests a language, in this order from: the download history, the spoken language and the file name. Whatever is not clear is shown as *not certain* and waits for your choice.

- **Save** writes the recognised language into the files of a title, the ticks take several. With the selection you set the language yourself; it then counts for every file of the title with a single audio track.
- Picture and sound stay as they are. **Undo** under *Saved* takes the tag out again.
- Files a torrent client still shares (hard link) or that are being written are left alone. When a file was replaced since the check, **Save** reads it again first.
- Saving works for MKV, MP4, M4V and AVI. **AVI** cannot hold a language and is packed as MKV on the way: picture and sound are taken over unchanged, and the AVI file only goes once the copy has been checked. *Undo* takes the language out, the file stays an MKV.
- **MKV takes seconds with `mkvtoolnix`** (part of the Docker image). Without it, and for MP4, the file is copied once.

Recognising the spoken language is an extra: `pip install "aniworld-plus[speech]"`. It runs entirely on your machine, only the speech model (about 75 MB) is fetched from Hugging Face the first time. Expect a few seconds per file. The Docker image lacks it, because a package it needs is not out for its Python version yet.

### Tracks out of time

In a file with several languages one of them may run a little late or early. All languages share music and noises. **Check now** compares them and lists titles that are off by 0.15 seconds or more.

- **Correct** moves the track. Nothing is encoded again, the file is copied once and measured again afterwards. When it still does not fit, the original stays.
- **The app cannot measure which track fits the picture.** Watch a moment of both first and choose the wrong one.
- **Undo** under *Corrected* moves it back.
- When a track has to move forward, the moment before the start of the picture is dropped. The app does not give up more than half a second of audible sound for that and leaves the file alone instead.
- When two tracks are cut differently, moving does not help. The app says so and leaves the file alone.

The check reads every file with several audio tracks, which can take hours the first time. After that only new and changed files are read. It needs the `align` extra, and `mkvtoolnix` for correcting; only MKV files are changed.

## Completeness check

**Run check** compares every title with the episode list online:

- *Complete* – everything that exists in your language is there.
- *n missing* – episodes that exist online in your language but not on disk.
- *n not out in German Dub yet* (*Dub pending* on the card) – episodes that exist online, but not yet in your language (e.g. the German dub is still coming). They are listed separately and not counted as missing.
- *Not found online* – the title could not be matched to a series. Press **Match** on the row, type a few letters and pick the right series from the suggestions; the row then shows *Matched by hand*.

Episodes you never want (e.g. specials you do not care about) can be ticked and hidden with **Ignore n picked**; **Show again** under *Ignored* brings them back.

Options:

- **Scope** – check every library or just one.
- **Stop check** – stops a running check; everything checked so far is kept, the rows of other libraries stay from the last run.
- **Download all missing** – queues every missing episode in one go (runs in the background, also when the phone screen turns off).
- Per title: **Download missing**, or open the title and tick single episodes.
- **Cloud / bell switches** per series: include it in Auto-Sync, send Telegram pushes. **All on / all off** sets them for a whole library.

The result is cached (`ANIWORLD_COMPLETENESS_CACHE_TTL`), so the next check only asks the site for what changed. **Settings → Library → Clear completeness cache** forces a full re-scan.

After the first check by hand it runs on its own once a week, at night when possible. `ANIWORLD_COMPLETENESS_DAYS` changes the number of days, `0` switches it off.

## Broken and duplicate files

With `ANIWORLD_CHECK_FILE_HEALTH=1` (default) the check also probes every video file once (cached) and reports:

- **Broken** – unreadable, no sound, or cut off.
- **Duplicate** – the same episode twice (e.g. `S01E003.mkv` and `S01E003 (1).mkv`).

On the series page each problem file has a button to delete it and queue the episode again. **Replace all broken files (n)** does that for every broken file at once. A replacement first downloads to a temporary name, the old file is only removed when the new one is complete.

## Series page

Click a title to see it season by season: what you have (with flags for the language of your copy), what is missing, what is online in which language ("Online on"), and the reason for each gap. From here you can download single episodes, replace a file, or remove a duplicate.

Next: **[Auto-Sync & watch list →](05-autosync-watchlist.md)**
