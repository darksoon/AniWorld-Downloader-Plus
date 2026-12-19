# Notices

AniWorld-Downloader Plus is licensed under the GNU General Public License,
version 3 or (at your option) any later version. See [`LICENSE`](LICENSE).

It is built from the following works.

## AniWorld-Downloader

The downloader, site support, CLI and the original web UI come from
AniWorld-Downloader, <https://github.com/phoenixthrush/AniWorld-Downloader>,
Copyright (c) 2024-2026 phoenixthrush, Tmaster055, SiroxCW, Yezun-hikari,
licensed under the MIT License. The full license text, which applies to that
code, is kept in [`LICENSES/MIT-AniWorld-Downloader.txt`](LICENSES/MIT-AniWorld-Downloader.txt).

## MediaForge

Parts of the web UI design (theme tokens, app shell, shared components and a
few small helpers under `src/aniworld_plus/web/static/mf/`, and the error
explanations in `src/aniworld_plus/web/error_explain.py`) are based on MediaForge,
<https://github.com/PD-Codes/MediaForge>, Copyright (c) PD-Codes Team, licensed
under the GNU General Public License v3.0 or later. Files taken from it say so
in their header. The separately licensed captcha solver of MediaForge is not
part of this project.

## Changes

Everything else (library completeness check, file health and repair, queue
grouping, captcha parking, pause and time window, download history, Telegram
push and the reworked pages) was written for this project. The git history
records every change against AniWorld-Downloader.
