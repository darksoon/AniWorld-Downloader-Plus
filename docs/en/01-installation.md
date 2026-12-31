# Installation

[← Overview](README.md) · **Deutsch:** [Installation](../de/01-installation.md)

## Requirements

- **Python 3.11 or newer** (3.11 – 3.15 are tested on Linux, Windows and macOS).
- **FFmpeg** in your `PATH`. Plus checks for it and tries to install it on first start; `aniworldplus doctor` tells you if it is missing.
- **Chromium** for the sites that show a captcha (AniWorld, SerienStream). It is installed automatically the first time it is needed.
- On a server without a screen: **Xvfb** (`apt install xvfb`) so the browser can run invisibly. The Docker image already contains it.

## Option 1: pip (simplest)

```bash
python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
aniworldplus -w
```

`-w` starts the Web UI on <http://localhost:8080>. Useful extra flags:

| Flag | Effect |
| --- | --- |
| `--web-port 8081` | Another port. |
| `--web-expose` | Listen on all interfaces, so other devices in your network can open it. |
| `--web-auth` | Turn on accounts and login (recommended together with `--web-expose`). |
| `--no-browser` | Do not open a browser tab on start (servers, autostart). |

## Option 2: pipx (recommended if you also use the original)

Plus installs as the package `aniworld-plus` with the commands `aniworldplus` and `aniworld-plus` and the Python module `aniworld_plus`. Since 5.12.2 it shares nothing with the original `aniworld`, so both can even live in the same Python environment. pipx keeps things tidy anyway, each program gets its own:

```bash
pipx install "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
```

`pipx upgrade aniworld-plus` fetches the latest version from GitHub. If it says "unchanged", `pipx install --force` with the same URL always works (see [Updating](#updating)).

> **Coming from Plus 5.12.1 or older?** Those versions used the Python module `aniworld`, like the original, and could break each other in one environment. Uninstall the old Plus first (`pip uninstall aniworld-plus` or `pipx uninstall aniworld-plus`), reinstall the original if you use it (`pip install --force-reinstall aniworld`), then install Plus again as above. Your settings in `~/.aniworld` stay.
>
> **Windows:** check with `where aniworldplus` which one runs. If it points into `Python3xx\Scripts` instead of `.local\bin` (pipx), an older `pip install` is still there and comes first.

## Option 3: Docker

```bash
git clone https://github.com/darksoon/AniWorld-Downloader-Plus.git
cd AniWorld-Downloader-Plus
mkdir -p Downloads
docker compose up -d --build
```

- Web UI: <http://localhost:8080>, only reachable from the same machine.
- For your whole network: turn the login on (`ANIWORLD_WEB_AUTH: "1"` in the Compose file) and put `ANIWORLD_BIND=0.0.0.0` into a `.env` next to `docker-compose.yaml`.
- Downloads: `./Downloads` on the host (mounted to `/app/Downloads`).
- The volume `aniworld-data` keeps database, `.env` and themes.
- Logs: `docker compose logs -f` · Stop: `docker compose down`.
- Update: `git pull && docker compose up -d --build`.

To point Plus at an existing media folder, change the volume, e.g. `- /srv/media/Anime:/app/Downloads`. Extra libraries (a second folder for series, one for movies …) need their own volume each; add them in **Settings → Library → Custom Paths** afterwards.

## Run it in the background

### Linux (systemd)

`/etc/systemd/system/aniworld-plus.service`:

```ini
[Unit]
Description=AniWorld-Downloader Plus
After=network-online.target

[Service]
User=media
ExecStart=/home/media/.local/bin/aniworldplus -w --web-expose --web-auth --no-browser
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now aniworld-plus
```

Use the path that `which aniworldplus` shows. On a server without a screen, install `xvfb`; Plus starts it by itself when it needs a browser.

### Windows

Create a shortcut with the target `aniworldplus -w --no-browser` and put it into `shell:startup`, or run it as a scheduled task "at log on".

## Updating

| Installed with | Update |
| --- | --- |
| pip | `python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"` |
| pipx | `pipx upgrade aniworld-plus` (or `pipx install --force "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"`) |
| Docker | `git pull && docker compose up -d --build` |

`aniworldplus version --check` tells you when a new release is out. In the web UI, admins then see **Update available** next to the version number at the bottom. A click shows what is new and the right command. Turn it off: **Settings → General → Look for updates**. Release notes: [Releases](https://github.com/darksoon/AniWorld-Downloader-Plus/releases).

## Check the installation

```bash
aniworldplus doctor
```

It lists FFmpeg, Chromium, Xvfb, free disk space, the config file, whether the Web UI answers and whether a newer release exists.

Next: **[First setup →](02-first-setup.md)**
