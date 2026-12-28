<p align="center">
  <img src=".github/assets/plus/hero.png" alt="AniWorld-Downloader Plus – Keep every season complete." width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: GPL-3.0-or-later" src="https://img.shields.io/badge/license-GPL--3.0--or--later-7c3aed"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-a78bfa">
  <img alt="Self-hosted" src="https://img.shields.io/badge/self--hosted-web%20UI-22c55e">
  <a href="README.de.md"><img alt="Deutsch" src="https://img.shields.io/badge/README-Deutsch-9191b0"></a>
</p>

# AniWorld-Downloader Plus

You have a shelf of anime and series on your server, and somewhere in there a
season stops at episode 9, a file has no sound and a dub came out months ago
that you never fetched. **Plus finds all of that and fixes it.**

It is a self-hosted download manager for anime, series and movies from AniWorld,
SerienStream and other supported sites. It compares every title folder on your
disk with the episode lists online, shows what is missing, checks your files
for damage and keeps a calm, readable queue while it fills the gaps.

Plus is a fork of [AniWorld-Downloader](https://github.com/phoenixthrush/AniWorld-Downloader)
and keeps its downloader, site support and CLI. Everything below was added on
top. Fixes that fit the original are offered there as pull requests too.

> 📖 **[Wiki: installation, first setup, every screen, CLI and all options](https://github.com/darksoon/AniWorld-Downloader-Plus/wiki)** – in English and German, with screenshots.

## A look inside

<table>
  <tr>
    <td width="50%"><img src=".github/assets/plus/home.png" alt="Home with search and your library"><br><b>Home.</b> One search for every site you use, and right below it the titles in your library that have new episodes waiting — one click fetches them.</td>
    <td width="50%"><img src=".github/assets/plus/library.png" alt="Library with status on every poster"><br><b>Library.</b> Every poster says where the title stands: complete, episodes missing, dub pending or broken files.</td>
  </tr>
  <tr>
    <td><img src=".github/assets/plus/series.png" alt="Series page with episode strip and file health"><br><b>One title, at a glance.</b> Season strip, what is missing, what waits for the German dub, which file is damaged — and one click to fetch it.</td>
    <td><img src=".github/assets/plus/queue.png" alt="Download queue grouped by what needs doing"><br><b>Queue.</b> Grouped by what needs you: downloading, waiting, needs attention, done. Remaining time and size, pause it or let it run only at night.</td>
  </tr>
  <tr>
    <td><img src=".github/assets/plus/autosync.png" alt="Auto-Sync with followed series"><br><b>Auto-Sync.</b> A cloud per series decides what gets new episodes on its own. Check first what the next run would queue — nothing is downloaded until you say so. The <b>calendar</b> shows what comes out when on AniWorld and SerienStream, with your own series marked. The library also lists <b>film series</b> with missing parts (compared with Wikidata, only film numbers are sent).</td>
    <td><img src=".github/assets/plus/history.png" alt="History and statistics"><br><b>History.</b> What came in, from which host, in which format, how fast — and how much space HEVC saved you.</td>
  </tr>
  <tr>
    <td><img src=".github/assets/plus/settings.png" alt="Settings with tabs and download window"><br><b>Settings.</b> Grouped in tabs, saved the moment you change them. Set a download window and the queue only runs at night.</td>
    <td><img src=".github/assets/plus/bell.png" alt="Notifications"><br><b>Notifications.</b> Finished downloads, a captcha that needs you, a throttling site, low disk space — in the bell, and on Telegram if you like.</td>
  </tr>
</table>

<p align="center">
  <img src=".github/assets/plus/mobile-home.png" alt="Home on a phone" width="24%">
  <img src=".github/assets/plus/mobile-library.png" alt="Library on a phone" width="24%">
  <img src=".github/assets/plus/mobile-series.png" alt="Series page on a phone" width="24%">
  <img src=".github/assets/plus/mobile-queue.png" alt="Queue on a phone" width="24%">
</p>
<p align="center"><sub>Built for the phone too: bottom navigation, nothing scrolls sideways, and it installs as an app on your home screen. Screenshots show a demo library.</sub></p>

### And in the terminal

The same features from the command line, talking to the running web UI — with `--json` for scripts.

<table>
  <tr>
    <td width="50%"><img src=".github/assets/plus/cli-queue.png" alt="aniworldplus queue"><br><code>aniworldplus queue</code> — grouped like the web UI, live with <code>--watch</code>.</td>
    <td width="50%"><img src=".github/assets/plus/cli-library-missing.png" alt="aniworldplus library missing"><br><code>aniworldplus library missing</code> — every gap in your library.</td>
  </tr>
  <tr>
    <td><img src=".github/assets/plus/cli-history-stats.png" alt="aniworldplus history stats"><br><code>aniworldplus history stats</code> — episodes per day, hosts, HEVC savings.</td>
    <td><img src=".github/assets/plus/cli-doctor.png" alt="aniworldplus doctor"><br><code>aniworldplus doctor</code> — ffmpeg, browser, disk space, server, updates.</td>
  </tr>
</table>


## What Plus adds

**Library completeness check**
- Compares every title folder with the episode list online (AniWorld and
  SerienStream, per library) and shows what is missing, episode by episode.
- Knows dubs that lag behind: an episode that is not out in your language yet
  is listed as waiting, not as missing.
- Films and specials are counted apart, single episodes can be ignored for good.
- Match a folder to a series by hand when the search guesses wrong.
- A page per title: completeness ring, season strip, missing episodes and file
  health in one place.
- Double episodes (`S01E01E02`, `S01E01-E02`) count for every episode they hold.
- Download the missing episodes of one title, of a picked set, or of everything
  at once (with a preview first), or copy the matching CLI command.

**File health**
- Probes every file (cached) and lists unreadable, silent, cut-off and duplicate
  files. Broken files can be downloaded again; the old file is only deleted once
  the new one reads fine and is at least as long.

**Queue**
- Grouped by what needs doing: running, waiting, needs attention, done.
- Errors come with a cause and a next step instead of a raw trace.
- An episode waiting on a captcha nobody solved is parked instead of failed; the
  queue goes on, and you solve it later.
- Pause by hand, a daily time window ("only download at night") and an automatic
  back-off when a site starts throttling.
- Never queues the same episode twice, and checks free disk space before every
  episode.

**History and statistics**
- Every episode with host, language, size, speed and duration.
- Week, month, 30 days or all time: episodes per day, data, success rate per
  host and the space saved by an external HEVC job.

**Optional notifications**
- Telegram messages for waiting captchas, better versions, new German dubs, requests
  and finished downloads, set up in the settings in a minute.

Settings changed in the web UI are saved to `~/.aniworld/.env` right away and survive a restart
(`ANIWORLD_SETTINGS_SAVE=0` turns that off).

## Quick start

With **Python 3.11 or newer**:

```bash
python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
aniworldplus -w
```

Open [localhost:8080](http://localhost:8080). Plus installs as the package
`aniworld-plus` with the command `aniworldplus` (or `aniworld-plus`), so it does
not clash with the original `aniworld` command. To run both side by side, give
each its own environment, e.g. `pipx install "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"`
(since 5.12.2 both can even share one environment). Your settings
in `~/.aniworld` keep working. Coming from Plus 5.12.1 or older: run
`pip uninstall aniworld-plus` first, then install again.

## Supported Sites

AniWorld and SerienStream are the main focus of the project.

See the supported sites documentation (see `src/aniworld_plus/.env.example`) for accepted URLs, search capabilities and site switches. These are implemented integrations; availability depends on the source, title, hoster and connection.

| Site | Content | Interfaces | Web UI default |
| --- | --- | --- | --- |
| AniWorld | Anime and anime movies | CLI, Python, Web UI | Enabled |
| SerienStream | Series | CLI, Python, Web UI | Enabled |
| MegaKino | Movies and series | CLI, Python, Web UI | Enabled |
| Filmo | Movies | CLI, Python, Web UI | Enabled |
| Mediathek (ARD, ZDF, ARTE, KiKA …) | Movies, series and documentaries | CLI, Python, Web UI | Enabled |
| Internet Archive (German uploads) | Old films, rare series | CLI, Python, Web UI | Disabled |
| Moflix | Movies and series | CLI, Python, Web UI | Disabled |
| MangaFire (not working at the moment) | Manga | CLI, Python, Web UI | Disabled |
| FilmPalast | Movies and series | CLI, Python, Web UI | Enabled |
| Hanime | Adult animation | CLI, Python, Web UI | Disabled |
| HentaiTV | Adult animation | CLI, Python, Web UI | Disabled |
| AnimeIDHentai | Adult animation | CLI, Python | No tab |
| HentaiHaven | Adult animation | CLI, Python, Web UI | Disabled |
| Kinox | Movies and series | CLI, Python, Web UI | Disabled |
| BurningSeries | Series | CLI, Python, Web UI | Disabled |

"Disabled by default" refers to Web UI visibility; direct CLI URLs remain accepted. Hanime (`hanime.tv`), HentaiTV (`hentai.tv`) and HentaiHaven (`hentaihaven.xxx`) have optional Web UI tabs, enabled with `ANIWORLD_ENABLE_HTV=1`, `ANIWORLD_ENABLE_HENTAITV=1` and `ANIWORLD_ENABLE_HENTAIHAVEN=1`. AnimeIDHentai (`animeidhentai.com`) supports direct CLI URLs and Python use. See adult-site usage (see `src/aniworld_plus/.env.example`) for examples.

### Stream Hosters

Sites list the titles; stream hosters provide the video links. The table describes implemented extraction functions.

| Hoster | Stream extraction | Preview extraction |
| --- | --- | --- |
| VOE | Implemented | Implemented |
| Filemoon | Implemented | Not implemented |
| Doodstream | Implemented | Not implemented |
| MegaKino | Implemented | Not implemented |
| Gupload | Implemented | Not implemented |
| MoflixClick | Implemented | Not implemented |
| Uqload | Implemented | Not implemented |
| Vidara | Implemented | Not implemented |
| Vixeo | Implemented | Not implemented |
| Vidmoly | Implemented | Implemented |
| Vidoza | Implemented | Implemented |

If a hoster fails, the downloader can try others in your configured fallback order, provided the title offers them in the selected language. It does not automatically switch languages. Use the live provider checks (see `src/aniworld_plus/.env.example`) to test current source and hoster links. Those scripts resolve URLs; a complete download and playback or decoding check are needed to verify the resulting file.


## CLI Usage

Replace `SUPPORTED_URL` with an episode, season, series, movie, or chapter URL from a supported site:

```bash
aniworldplus "SUPPORTED_URL"
```

To choose a language and provider without opening the menu:

```bash
aniworldplus --no-menu --language "German Dub" --provider VOE "https://aniworld.to/anime/highschool-dxd/staffel-1/episode-1"
```

If the browser opens for AniWorld or SerienStream, the downloader tries to select your provider and language and complete verification automatically. If a challenge needs your input, use the browser or **Solve captcha** in the Web UI queue.

For all options, more examples, or your installed version:

```bash
aniworldplus --help
aniworldplus --examples
aniworldplus --version
```


### Commands for the running Web UI

These commands talk to a running Web UI (`aniworldplus -w`), so a download started from the terminal goes through the same queue, pause window, disk check and history as one started in the browser. Point them at another machine with `--server URL` or `ANIWORLD_SERVER` (default `http://127.0.0.1:8080`); with accounts enabled, pass an API key from the settings with `--api-key` or `ANIWORLD_API_KEY`.

```bash
aniworldplus queue                       # grouped like the Web UI: downloading, waiting, needs attention, done
aniworldplus queue --watch               # live view
aniworldplus queue add URL… -l de -p VOE # series, season or episode URLs
aniworldplus queue pause | resume | run-now | status
aniworldplus queue window 01:00-07:00    # or: window off
aniworldplus queue retry ID | resume-missing ID | unpark ID
aniworldplus queue cancel ID [--force] | rm ID | clear-completed

aniworldplus library check --wait        # exit 0 complete, 1 gaps
aniworldplus library missing [--folder NAME]
aniworldplus library queue-missing --folder NAME | --all
aniworldplus library health              # broken and duplicate files

aniworldplus history [--limit N --status failed --search TEXT]
aniworldplus history stats --range week|month|30d|all

aniworldplus autosync [status | run | preview]
aniworldplus search "frieren" --site aniworld --site sto   # local, no Web UI needed
aniworldplus doctor                      # ffmpeg, Chromium, Xvfb, disks, config, Web UI, latest release
aniworldplus config path | show | get KEY | set KEY VALUE  # secrets are masked
aniworldplus version [--check]
eval "$(aniworldplus completion bash)"   # or: source <(aniworldplus completion zsh)
```

Every command takes `--json` for scripts. Colours follow the terminal: piped output and `NO_COLOR=1` are plain text. Exit codes: `0` ok, `1` a problem was found or the action failed, `2` usage error, `3` the Web UI is not reachable. Destructive actions ask first; `--yes` skips the question (and is required without a terminal).

## Docker

There is no prebuilt image yet; Compose builds it from the repository:

```bash
git clone https://github.com/darksoon/AniWorld-Downloader-Plus.git
cd AniWorld-Downloader-Plus
mkdir -p Downloads
docker compose up -d --build
```

Open [localhost:8080](http://localhost:8080) when the container is ready. The image includes FFmpeg, Chromium, Xvfb, and the EPUB, SSO and Discord extras. Its entrypoint starts a virtual display before launching the app, including when you supply a custom command.

The terminal menu in the Docker image offers only Download and uses your configured download folder.

- The Web UI is only reachable from the same machine. To open it for your network, turn the login on (`ANIWORLD_WEB_AUTH: "1"` in the Compose file) and put `ANIWORLD_BIND=0.0.0.0` into a `.env` next to `docker-compose.yaml`.
- Downloads are saved to `./Downloads` on your machine.
- The `aniworld-data` volume keeps the database, `.env`, and custom themes across container recreation.
- Use `docker compose logs -f` to view logs and `docker compose down` to stop the app.

To update and restart:

```bash
git pull
docker compose up -d --build
```

The Compose file includes configuration examples. Set persistent options in its `environment:` block, or load a host `.env` file using `env_file`. Settings marked *resets after restart* in the Web UI only affect the running process.


## Configuration and Integrations

Configuration lives in `~/.aniworld/.env` by default. Set `ANIWORLD_INSTALL_FOLDER` to change the app data directory. See [`src/aniworld_plus/.env.example`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/src/aniworld_plus/.env.example) for available settings and defaults.

Many settings can be changed in the Web UI. Those marked *resets after restart* must also be set in your `.env` or deployment environment to persist. Saved themes, database records, and Discord bot settings are stored separately and survive restarts when the app data is retained.

**Optional features:** the standard installation includes the Web UI and terminal dependencies. Install an extra for EPUB output, OIDC login, or Discord requests:

```bash
python -m pip install "aniworld-plus[epub] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
python -m pip install "aniworld-plus[sso] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
python -m pip install "aniworld-plus[discord] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
python -m pip install "aniworld-plus[speech] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
python -m pip install "aniworld-plus[align] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
```

`speech` recognises the spoken language of audio tracks without a language tag, on your own machine. `align` moves a second language into time with the picture when it is added to an existing file. Use `"aniworld-plus[all]"` to install all of them except `speech`. Docker builds include the same; the standalone build workflow includes the EPUB extra.

**API:** search, manage the queue, and access library and settings operations through JSON endpoints. Create a key in **Settings → API Keys**, then send it with your requests:

```bash
curl -H "X-API-Key: YOUR_API_KEY" http://localhost:8080/api/queue
```

Keys have read, read-and-download, or full-access permissions. They cannot manage other API keys. The settings page includes an endpoint reference with examples.

**Appearance:** use **Settings → Appearance** for custom CSS and background shaders. The [`themes/`](https://github.com/darksoon/AniWorld-Downloader-Plus/tree/main/themes) directory contains a light theme and a documented CSS template. For community themes and installation instructions, see [aniworld-themes](https://github.com/SiroxCW/aniworld-themes) by SiroxCW. To recover from a theme that hides controls, open `/settings?nocss=1`.

**Python:** all public site models are available from `aniworldplus` or `aniworld.models`. Search and genre functions share `aniworld.search`; see Genre Search (see `src/aniworld_plus/.env.example`) for supported filters and site limits. The [`examples/`](https://github.com/darksoon/AniWorld-Downloader-Plus/tree/main/examples) directory demonstrates models, metadata, downloads, and genre queries.


## Contributing

Bug reports and pull requests are welcome in the
[issue tracker](https://github.com/darksoon/AniWorld-Downloader-Plus/issues).
Problems with the downloader or a site that also happen in the original
AniWorld-Downloader are best reported there, so every user gets the fix.

Run the tests with `python -m pip install -e ".[test]"` and `python -m pytest`.

## Legal Disclaimer

AniWorld-Downloader Plus is an independent client-side tool, unaffiliated with the supported sites and stream providers. It saves downloads to locations you choose and relies on third-party services for content hosting.

You are responsible for how you use it and for following the laws and terms that apply where you live. The project is provided "as is". Its maintainers are not responsible for third-party content, external links, or the availability, accuracy, legality, or reliability of outside services.

Questions about content hosted by another service should be directed to that service.

## License

AniWorld-Downloader Plus is licensed under the
[GNU General Public License v3.0 or later](LICENSE).

It contains code from AniWorld-Downloader (MIT License, see
[`LICENSES/MIT-AniWorld-Downloader.txt`](LICENSES/MIT-AniWorld-Downloader.txt))
and web UI parts based on MediaForge (GPL-3.0-or-later). See
[`NOTICE.md`](NOTICE.md) for details.
