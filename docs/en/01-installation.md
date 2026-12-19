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

Plus installs as the package `aniworld-plus` with the commands `aniworldplus` and `aniworld-plus`, so it does not clash with the original `aniworld` command. Both still contain the Python module `aniworld`, so they cannot share one Python environment. pipx gives each program its own:

```bash
pipx install "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
pipx upgrade aniworld-plus
```

> **Coming from Plus 5.11 or older?** Those versions were still called `aniworld`. Run `pip uninstall aniworld` once, then install again as above. Your settings in `~/.aniworld` stay.

## Option 3: Docker

```bash
git clone https://github.com/darksoon/AniWorld-Downloader-Plus.git
cd AniWorld-Downloader-Plus
mkdir -p Downloads
docker compose up -d --build
```

- Web UI: <http://localhost:8080>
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
ExecStart=/home/media/.local/bin/aniworldplus -w --web-expose --no-browser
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
| pipx | `pipx upgrade aniworld-plus` |
| Docker | `git pull && docker compose up -d --build` |

`aniworldplus version --check` (or the update hint in the Web UI footer) tells you when a new release is out. Release notes: [Releases](https://github.com/darksoon/AniWorld-Downloader-Plus/releases).

## Check the installation

```bash
aniworldplus doctor
```

It lists FFmpeg, Chromium, Xvfb, free disk space, the config file, whether the Web UI answers and whether a newer release exists.

Next: **[First setup →](02-first-setup.md)**
