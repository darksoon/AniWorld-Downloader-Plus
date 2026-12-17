# AniWorld-Downloader Plus

A download manager for anime, series and movies from AniWorld, SerienStream and
other supported sites, with a web UI built around **keeping a library complete**.

It started as a fork of [AniWorld-Downloader](https://github.com/phoenixthrush/AniWorld-Downloader)
and keeps its downloader, site support and CLI. On top of that it adds the
library tools below and a reworked web UI. Features that fit the original
project are offered there as pull requests as well.

## What Plus adds

**Library completeness check**
- Compares every title folder with the episode list online (AniWorld and
  SerienStream, per library) and shows what is missing, episode by episode.
- Knows dubs that lag behind: an episode that is not out in your language yet
  is listed as waiting, not as missing.
- Films and specials are counted apart, single episodes can be ignored for good.
- Match a folder to a series by hand when the search guesses wrong.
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
- Every episode with host, language, size and duration; weekly totals and a
  success rate per host.

**Optional notifications**
- Telegram push when a download waits on a captcha (with a direct link to solve
  it), configured through `ANIWORLD_TELEGRAM_ENV_FILE`.

## Quick start

With **Python 3.11 or newer**:

```bash
python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
aniworld -w
```

Open [localhost:8080](http://localhost:8080). Plus installs as the `aniworld`
package and replaces the original if both are installed; your settings in
`~/.aniworld` keep working.

## Supported Sites

AniWorld and SerienStream are the main focus of the project.

See the supported sites documentation (see `src/aniworld/.env.example`) for accepted URLs, search capabilities and site switches. These are implemented integrations; availability depends on the source, title, hoster and connection.

| Site | Content | Interfaces | Web UI default |
| --- | --- | --- | --- |
| AniWorld | Anime and anime movies | CLI, Python, Web UI | Enabled |
| SerienStream | Series | CLI, Python, Web UI | Enabled |
| MegaKino | Movies and series | CLI, Python, Web UI | Enabled |
| Filmo | Movies | CLI, Python, Web UI | Enabled |
| Moflix | Movies and series | CLI, Python, Web UI | Disabled |
| MangaFire | Manga | CLI, Python, Web UI | Enabled |
| FilmPalast | Movies | CLI, Python, Web UI | Enabled |
| Hanime | Adult animation | CLI, Python, Web UI | Disabled |
| HentaiTV | Adult animation | CLI, Python, Web UI | Disabled |
| AnimeIDHentai | Adult animation | CLI, Python | No tab |
| HentaiHaven | Adult animation | CLI, Python, Web UI | Disabled |
| Kinox | Movies and series | CLI, Python, Web UI | Disabled |
| BurningSeries | Series | CLI, Python, Web UI | Disabled |

"Disabled by default" refers to Web UI visibility; direct CLI URLs remain accepted. Hanime (`hanime.tv`), HentaiTV (`hentai.tv`) and HentaiHaven (`hentaihaven.xxx`) have optional Web UI tabs, enabled with `ANIWORLD_ENABLE_HTV=1`, `ANIWORLD_ENABLE_HENTAITV=1` and `ANIWORLD_ENABLE_HENTAIHAVEN=1`. AnimeIDHentai (`animeidhentai.com`) supports direct CLI URLs and Python use. See adult-site usage (see `src/aniworld/.env.example`) for examples.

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
| Vidara | Implemented | Not implemented |
| Vixeo | Implemented | Not implemented |
| Vidmoly | Implemented | Implemented |
| Vidoza | Implemented | Implemented |

If a hoster fails, the downloader can try others in your configured fallback order, provided the title offers them in the selected language. It does not automatically switch languages. Use the live provider checks (see `src/aniworld/.env.example`) to test current source and hoster links. Those scripts resolve URLs; a complete download and playback or decoding check are needed to verify the resulting file.


## CLI Usage

Replace `SUPPORTED_URL` with an episode, season, series, movie, or chapter URL from a supported site:

```bash
aniworld "SUPPORTED_URL"
```

To choose a language and provider without opening the menu:

```bash
aniworld --no-menu --language "German Dub" --provider VOE "https://aniworld.to/anime/highschool-dxd/staffel-1/episode-1"
```

If the browser opens for AniWorld or SerienStream, the downloader tries to select your provider and language and complete verification automatically. If a challenge needs your input, use the browser or **Solve captcha** in the Web UI queue.

For all options, more examples, or your installed version:

```bash
aniworld --help
aniworld --examples
aniworld --version
```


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

Configuration lives in `~/.aniworld/.env` by default. Set `ANIWORLD_INSTALL_FOLDER` to change the app data directory. See [`src/aniworld/.env.example`](https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/src/aniworld/.env.example) for available settings and defaults.

Many settings can be changed in the Web UI. Those marked *resets after restart* must also be set in your `.env` or deployment environment to persist. Saved themes, database records, and Discord bot settings are stored separately and survive restarts when the app data is retained.

**Optional features:** the standard installation includes the Web UI and terminal dependencies. Install an extra for EPUB output, OIDC login, or Discord requests:

```bash
python -m pip install "aniworld[epub] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
python -m pip install "aniworld[sso] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
python -m pip install "aniworld[discord] @ git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
```

Use `"aniworld[all]"` to install all three extras. Docker builds include them; the standalone build workflow includes the EPUB extra.

**API:** search, manage the queue, and access library and settings operations through JSON endpoints. Create a key in **Settings → API Keys**, then send it with your requests:

```bash
curl -H "X-API-Key: YOUR_API_KEY" http://localhost:8080/api/queue
```

Keys have read, read-and-download, or full-access permissions. They cannot manage other API keys. The settings page includes an endpoint reference with examples.

**Appearance:** use **Settings → Appearance** for custom CSS and background shaders. The [`themes/`](https://github.com/darksoon/AniWorld-Downloader-Plus/tree/main/themes) directory contains a light theme and a documented CSS template. For community themes and installation instructions, see [aniworld-themes](https://github.com/SiroxCW/aniworld-themes) by SiroxCW. To recover from a theme that hides controls, open `/settings?nocss=1`.

**Python:** all public site models are available from `aniworld` or `aniworld.models`. Search and genre functions share `aniworld.search`; see Genre Search (see `src/aniworld/.env.example`) for supported filters and site limits. The [`examples/`](https://github.com/darksoon/AniWorld-Downloader-Plus/tree/main/examples) directory demonstrates models, metadata, downloads, and genre queries.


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
