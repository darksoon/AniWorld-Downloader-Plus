"""aniworld completion bash|zsh: tab completion for the new commands."""

from __future__ import annotations

from . import EXIT_OK

TREE = {
    "queue": "list add status pause resume run-now window retry resume-missing unpark cancel rm clear-completed",
    "library": "status check missing queue-missing health",
    "history": "list stats",
    "autosync": "status run preview",
    "search": "",
    "doctor": "",
    "config": "path show get set",
    "version": "",
    "completion": "bash zsh",
}
COMMON = "--json --plain --no-color --server --api-key --yes --help"

BASH = """# aniworld completion for bash. Load with:  eval "$(aniworldplus completion bash)"
_aniworld() {{
    local cur cmd
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    cmd="${{COMP_WORDS[1]}}"
    if [ "$COMP_CWORD" -eq 1 ]; then
        COMPREPLY=( $(compgen -W "{commands} --help" -- "$cur") )
        return
    fi
    case "$cur" in -*) COMPREPLY=( $(compgen -W "{common}" -- "$cur") ); return;; esac
    if [ "$COMP_CWORD" -eq 2 ]; then
        case "$cmd" in
{cases}
        esac
    fi
}}
complete -o default -F _aniworld aniworldplus aniworld-plus
"""

ZSH = """#compdef aniworldplus aniworld-plus
# aniworld completion for zsh. Load with:  source <(aniworldplus completion zsh)
_aniworld() {{
    local -a commands
    commands=({commands})
    if (( CURRENT == 2 )); then
        _describe 'command' commands
        return
    fi
    case "$words[2]" in
{cases}
    esac
    _files
}}
compdef _aniworld aniworldplus aniworld-plus
"""


def register(add, common):
    p = add("completion", "print a shell completion script")
    p.add_argument("shell", choices=("bash", "zsh"))
    p.set_defaults(handler=cmd_completion)


def script(shell):
    if shell == "bash":
        cases = "\n".join(
            f'            {name}) COMPREPLY=( $(compgen -W "{words}" -- "$cur") );;'
            for name, words in TREE.items()
            if words
        )
        return BASH.format(commands=" ".join(TREE), common=COMMON, cases=cases)
    cases = "\n".join(
        f"        {name}) (( CURRENT == 3 )) && {{ compadd {words}; return }} ;;"
        for name, words in TREE.items()
        if words
    )
    return ZSH.format(commands=" ".join(TREE), cases=cases)


def cmd_completion(ctx):
    text = script(ctx.args.shell)
    if ctx.json:
        ctx.out.json({"shell": ctx.args.shell, "script": text})
        return EXIT_OK
    print(text, file=ctx.out.file, end="")
    return EXIT_OK
