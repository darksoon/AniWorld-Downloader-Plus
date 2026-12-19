# CLI

[← Notifications](06-notifications-integrations.md) · **Deutsch:** [CLI](../de/07-cli.md)

The command is `aniworldplus` (alias `aniworld-plus`).

## Download directly

```bash
aniworldplus "https://aniworld.to/anime/stream/frieren-beyond-journeys-end"
aniworldplus --no-menu --language "German Dub" --provider VOE "https://aniworld.to/anime/stream/frieren-beyond-journeys-end/staffel-1/episode-1"
```

Without `--no-menu` an interactive menu lets you pick episodes, language and hoster. `aniworldplus --help` and `aniworldplus --examples` list every option.

## Talk to the running Web UI

These commands use the queue, download window, disk check and history of the Web UI, exactly as if you clicked there.

```bash
aniworldplus queue                       # downloading, waiting, needs a look, done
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
aniworldplus search "frieren" --site aniworld --site sto   # works without the Web UI
aniworldplus doctor
aniworldplus config path | show | get KEY | set KEY VALUE  # secrets are masked
aniworldplus version [--check]
```

<img src="../../.github/assets/plus/cli-queue.png" width="820">

### Another machine

```bash
aniworldplus --server http://192.168.1.10:8080 --api-key KEY queue
```

or set `ANIWORLD_SERVER` and `ANIWORLD_API_KEY` in the `.env`. A key is only needed when the Web UI has login enabled.

### Scripts

- Every command accepts `--json`.
- Exit codes: `0` ok · `1` a problem was found or the action failed · `2` usage error · `3` Web UI not reachable.
- Destructive actions ask first; `--yes` skips the question (required without a terminal).
- Colours follow the terminal; `NO_COLOR=1` or piping gives plain text.

Example – a nightly cron job that reports gaps:

```bash
aniworldplus library check --wait --json > /tmp/check.json || echo "library has gaps"
```

### Tab completion

```bash
eval "$(aniworldplus completion bash)"     # in ~/.bashrc
source <(aniworldplus completion zsh)      # in ~/.zshrc
```

Next: **[Configuration →](08-configuration.md)**
