# CLI

[← Benachrichtigungen](06-notifications-integrations.md) · **English:** [CLI](../en/07-cli.md)

Der Befehl heißt `aniworldplus` (gleichwertig: `aniworld-plus`).

## Direkt laden

```bash
aniworldplus "https://aniworld.to/anime/stream/frieren-beyond-journeys-end"
aniworldplus --no-menu --language "German Dub" --provider VOE "https://aniworld.to/anime/stream/frieren-beyond-journeys-end/staffel-1/episode-1"
```

Ohne `--no-menu` wählst du Folgen, Sprache und Hoster in einem Menü. `aniworldplus --help` und `aniworldplus --examples` zeigen alle Optionen.

## Mit der laufenden Weboberfläche arbeiten

Diese Befehle nutzen Warteschlange, Zeitfenster, Platzprüfung und Verlauf der Weboberfläche, genau als hättest du dort geklickt.

```bash
aniworldplus queue                       # lädt, wartet, braucht einen Blick, fertig
aniworldplus queue --watch               # Live-Ansicht
aniworldplus queue add URL… -l de -p VOE # Serien-, Staffel- oder Folgen-URLs
aniworldplus queue pause | resume | run-now | status
aniworldplus queue window 01:00-07:00    # oder: window off
aniworldplus queue retry ID | resume-missing ID | unpark ID
aniworldplus queue cancel ID [--force] | rm ID | clear-completed

aniworldplus library check --wait        # Exit 0 vollständig, 1 Lücken
aniworldplus library missing [--folder NAME]
aniworldplus library queue-missing --folder NAME | --all
aniworldplus library health              # kaputte und doppelte Dateien

aniworldplus history [--limit N --status failed --search TEXT]
aniworldplus history stats --range week|month|30d|all

aniworldplus autosync [status | run | preview]
aniworldplus search "frieren" --site aniworld --site sto   # geht auch ohne Weboberfläche
aniworldplus doctor
aniworldplus config path | show | get KEY | set KEY VALUE  # Geheimnisse werden ausgeblendet
aniworldplus version [--check]
```

<img src="../../.github/assets/plus/cli-queue.png" width="820">

### Anderer Rechner

```bash
aniworldplus --server http://192.168.1.10:8080 --api-key KEY queue
```

oder `ANIWORLD_SERVER` und `ANIWORLD_API_KEY` in der `.env` setzen. Ein Schlüssel ist nur nötig, wenn die Weboberfläche mit Anmeldung läuft.

### Skripte

- Jeder Befehl kann `--json`.
- Exit-Codes: `0` ok · `1` Problem gefunden oder Aktion fehlgeschlagen · `2` falsche Bedienung · `3` Weboberfläche nicht erreichbar.
- Was etwas löscht, fragt vorher nach; `--yes` überspringt die Frage (ohne Terminal Pflicht).
- Farben richten sich nach dem Terminal; `NO_COLOR=1` oder eine Umleitung ergibt reinen Text.

Beispiel – ein nächtlicher Cronjob, der Lücken meldet:

```bash
aniworldplus library check --wait --json > /tmp/check.json || echo "Bibliothek hat Lücken"
```

### Tab-Vervollständigung

```bash
eval "$(aniworldplus completion bash)"     # in ~/.bashrc
source <(aniworldplus completion zsh)      # in ~/.zshrc
```

Weiter: **[Konfiguration →](08-configuration.md)**
