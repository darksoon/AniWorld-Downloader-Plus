#!/usr/bin/env python3
"""Mirror docs/ into the GitHub wiki: python3 docs/build-wiki.py <wiki checkout>."""

import re
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parent
OUT = Path(sys.argv[1])
RAW = "https://raw.githubusercontent.com/darksoon/AniWorld-Downloader-Plus/main/"
BLOB = "https://github.com/darksoon/AniWorld-Downloader-Plus/blob/main/"
NAMES = {
    "README.md": ("Home", "Startseite"),
    "01-installation.md": ("Installation", "Installation-DE"),
    "02-first-setup.md": ("First-setup", "Einrichtung"),
    "03-web-ui.md": ("Web-UI-tour", "Rundgang-Weboberflaeche"),
    "04-library.md": ("Library", "Bibliothek"),
    "05-autosync-watchlist.md": ("Auto-Sync-and-watch-list", "Auto-Sync-und-Merkliste"),
    "10-users-requests.md": ("Users-and-requests", "Benutzer-und-Anfragen"),
    "11-addons.md": ("Addons", "Addons-einbinden"),
    "06-notifications-integrations.md": (
        "Notifications-and-integrations",
        "Benachrichtigungen-und-Anbindungen",
    ),
    "07-cli.md": ("CLI", "CLI-DE"),
    "08-configuration.md": ("Configuration", "Konfiguration"),
    "09-troubleshooting.md": ("Troubleshooting", "Probleme-und-FAQ"),
}
TITLES = {
    "en": [
        "Overview",
        "Installation",
        "First setup",
        "Web UI tour",
        "Library",
        "Auto-Sync & watch list",
        "Users & requests",
        "Notifications & integrations",
        "CLI",
        "Configuration",
        "Troubleshooting & FAQ",
    ],
    "de": [
        "Übersicht",
        "Installation",
        "Einrichtung",
        "Rundgang",
        "Bibliothek",
        "Auto-Sync & Merkliste",
        "Benutzer & Anfragen",
        "Benachrichtigungen",
        "CLI",
        "Konfiguration",
        "Probleme & FAQ",
    ],
}


def page(lang, file):
    return NAMES[file][0 if lang == "en" else 1]


def convert(lang, text):
    def link(m):
        target, anchor = m.group(1), m.group(2) or ""
        if target.startswith(("http", "mailto:")):
            return m.group(0)
        name = target.rsplit("/", 1)[-1]
        if name in NAMES:
            other = "en" if "../en/" in target else "de" if "../de/" in target else lang
            return f"]({page(other, name)}{anchor})"
        if target.startswith("../../"):
            return f"]({BLOB}{target[6:]}{anchor})"
        return f"]({BLOB}docs/{lang}/{target}{anchor})"

    text = re.sub(r"\]\(([^)#\s]+)(#[^)]*)?\)", link, text)
    text = re.sub(
        r'src="\.\./\.\./([^"]+)"', lambda m: f'src="{RAW}{m.group(1)}"', text
    )
    text = re.sub(
        r'src="\.\./images/([^"]+)"',
        lambda m: f'src="{RAW}docs/images/{m.group(1)}"',
        text,
    )
    return text


for lang in ("en", "de"):
    for file in NAMES:
        text = (DOCS / lang / file).read_text(encoding="utf-8")
        (OUT / f"{page(lang, file)}.md").write_text(
            convert(lang, text), encoding="utf-8"
        )

side = ["**🇬🇧 English**", ""]
side += [f"- [{t}]({page('en', f)})" for t, f in zip(TITLES["en"], NAMES)]
side += ["", "**🇩🇪 Deutsch**", ""]
side += [f"- [{t}]({page('de', f)})" for t, f in zip(TITLES["de"], NAMES)]
side += [
    "",
    "---",
    (
        "[Repository](https://github.com/darksoon/AniWorld-Downloader-Plus) · "
        "[Releases](https://github.com/darksoon/AniWorld-Downloader-Plus/releases)"
    ),
]
(OUT / "_Sidebar.md").write_text("\n".join(side) + "\n", encoding="utf-8")
(OUT / "_Footer.md").write_text(
    "These pages are generated from [`docs/`](https://github.com/darksoon/AniWorld-Downloader-Plus/tree/main/docs) "
    "in the repository – edits go there.\n",
    encoding="utf-8",
)
print("pages:", len(list(OUT.glob("*.md"))))
