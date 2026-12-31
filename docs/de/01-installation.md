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

Plus installiert sich als Paket `aniworld-plus` mit den Befehlen `aniworldplus` und `aniworld-plus` und dem Python-Modul `aniworld_plus`. Seit 5.12.2 teilt es nichts mehr mit dem Original `aniworld`, beide können sogar in derselben Python-Umgebung liegen. Mit pipx bleibt es trotzdem am saubersten, jedes Programm bekommt seine eigene:

```bash
pipx install "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"
```

`pipx upgrade aniworld-plus` holt die neueste Version von GitHub. Meldet es „unchanged“, klappt `pipx install --force` mit derselben Adresse immer (siehe [Aktualisieren](#aktualisieren)).

> **Du kommst von Plus 5.12.1 oder älter?** Diese Versionen nutzten wie das Original das Python-Modul `aniworld` und konnten sich in einer Umgebung gegenseitig kaputtmachen. Deinstalliere zuerst das alte Plus (`pip uninstall aniworld-plus` bzw. `pipx uninstall aniworld-plus`), installiere das Original neu, falls du es nutzt (`pip install --force-reinstall aniworld`), und dann Plus wie oben. Deine Einstellungen in `~/.aniworld` bleiben erhalten.
>
> **Windows:** Prüf mit `where aniworldplus`, welches gestartet wird. Zeigt es nach `Python3xx\Scripts` statt nach `.local\bin` (pipx), liegt dort noch eine ältere `pip install`-Version und kommt zuerst.

## Weg 3: Docker

```bash
git clone https://github.com/darksoon/AniWorld-Downloader-Plus.git
cd AniWorld-Downloader-Plus
mkdir -p Downloads
docker compose up -d --build
```

- Weboberfläche: <http://localhost:8080>, nur vom selben Rechner aus erreichbar.
- Für dein ganzes Netz: Anmeldung einschalten (`ANIWORLD_WEB_AUTH: "1"` in der Compose-Datei) und `ANIWORLD_BIND=0.0.0.0` in eine `.env` neben `docker-compose.yaml` schreiben.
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
ExecStart=/home/media/.local/bin/aniworldplus -w --web-expose --web-auth --no-browser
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
| pipx | `pipx upgrade aniworld-plus` (oder `pipx install --force "git+https://github.com/darksoon/AniWorld-Downloader-Plus.git"`) |
| Docker | `git pull && docker compose up -d --build` |

`aniworldplus version --check` zeigt dir, wenn es ein neues Release gibt. In der Weboberfläche steht für Admins dann **Update verfügbar** unten neben der Versionsnummer. Ein Klick zeigt, was neu ist, und den passenden Befehl. Abschalten: **Einstellungen → Allgemein → Nach Updates schauen**. Änderungen: [Releases](https://github.com/darksoon/AniWorld-Downloader-Plus/releases).

## Installation prüfen

```bash
aniworldplus doctor
```

Zeigt FFmpeg, Chromium, Xvfb, freien Speicher, die Konfigurationsdatei, ob die Weboberfläche antwortet und ob es ein neueres Release gibt.

Weiter: **[Einrichtung →](02-first-setup.md)**
