# Installation

[← Übersicht](README.md) · **English:** [Installation](../en/01-installation.md)

## Voraussetzungen

- **Python 3.11 oder neuer** (3.11 bis 3.15 werden unter Linux, Windows und macOS getestet).
- **FFmpeg** im `PATH`. Plus prüft das beim ersten Start und versucht es selbst zu installieren; `aniworldplus doctor` sagt dir, falls es fehlt.
- **Chromium** für die Seiten mit Captcha (AniWorld, SerienStream). Wird beim ersten Bedarf automatisch installiert.
- Auf einem Server ohne Bildschirm: **Xvfb** (`apt install xvfb`), damit der Browser unsichtbar laufen kann. Im Docker-Image ist es schon drin.

## Weg 1: pip (am einfachsten)

```bash
python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
aniworldplus -w
```

`-w` startet die Weboberfläche auf <http://localhost:8080>. Nützliche Zusätze:

| Option | Wirkung |
| --- | --- |
| `--web-port 8081` | Anderer Port. |
| `--web-expose` | Auf allen Netzwerkschnittstellen lauschen, damit andere Geräte im Netz drankommen. |
| `--web-auth` | Konten und Anmeldung einschalten (zusammen mit `--web-expose` empfohlen). |
| `--no-browser` | Beim Start keinen Browser-Tab öffnen (Server, Autostart). |

## Weg 2: pipx (empfohlen, wenn du auch das Original nutzt)

Plus installiert sich als Paket `aniworld-plus` mit den Befehlen `aniworldplus` und `aniworld-plus` und kommt dem Original-Befehl `aniworld` damit nicht in die Quere. Beide enthalten aber das Python-Modul `aniworld`, deshalb können sie sich keine Python-Umgebung teilen. pipx gibt jedem Programm seine eigene:

```bash
pipx install "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
pipx upgrade aniworld-plus
```

> **Du kommst von Plus 5.11 oder älter?** Diese Versionen hießen noch `aniworld`. Einmal `pip uninstall aniworld` ausführen, dann wie oben neu installieren. Deine Einstellungen in `~/.aniworld` bleiben erhalten.

## Weg 3: Docker

```bash
git clone https://github.com/darksoon/AniWorld-Downloader-Plus.git
cd AniWorld-Downloader-Plus
mkdir -p Downloads
docker compose up -d --build
```

- Weboberfläche: <http://localhost:8080>
- Downloads: `./Downloads` auf dem Host (eingebunden als `/app/Downloads`).
- Das Volume `aniworld-data` behält Datenbank, `.env` und Themes.
- Log: `docker compose logs -f` · Stoppen: `docker compose down`.
- Update: `git pull && docker compose up -d --build`.

Soll Plus in einen vorhandenen Medienordner schreiben, änderst du das Volume, z. B. `- /srv/media/Anime:/app/Downloads`. Weitere Bibliotheken (ein zweiter Ordner für Serien, einer für Filme …) brauchen je ein eigenes Volume; danach trägst du sie unter **Einstellungen → Bibliothek → Eigene Pfade** ein.

## Im Hintergrund laufen lassen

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

Nimm den Pfad, den `which aniworldplus` anzeigt. Auf einem Server ohne Bildschirm installierst du `xvfb`; Plus startet es selbst, wenn ein Browser gebraucht wird.

### Windows

Leg eine Verknüpfung mit dem Ziel `aniworldplus -w --no-browser` an und kopier sie nach `shell:startup`, oder richte eine geplante Aufgabe „bei Anmeldung“ ein.

## Aktualisieren

| Installiert mit | Update |
| --- | --- |
| pip | `python -m pip install -U "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"` |
| pipx | `pipx upgrade aniworld-plus` |
| Docker | `git pull && docker compose up -d --build` |

`aniworldplus version --check` (oder der Update-Hinweis unten in der Seitenleiste) zeigt dir, wenn es ein neues Release gibt. Änderungen: [Releases](https://github.com/darksoon/AniWorld-Downloader-Plus/releases).

## Installation prüfen

```bash
aniworldplus doctor
```

Zeigt FFmpeg, Chromium, Xvfb, freien Speicher, die Konfigurationsdatei, ob die Weboberfläche antwortet und ob es ein neueres Release gibt.

Weiter: **[Einrichtung →](02-first-setup.md)**
