"""aniworldplus config: the .env in the config folder."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ...secrets_policy import is_secret
from . import EXIT_OK, EXIT_PROBLEM, Abort, UsageError

MASK = "••••••••"
KEY_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$", re.ASCII)
ASCII_MASK = "********"


def register(add, common):
    parser = add(
        "config",
        "show, get and set values in the .env",
        description="The settings file (.env) in the config folder.\n\n"
        "Keys may be given without the ANIWORLD_ prefix and in any case.\n"
        "A running web UI reads the file at start, restart it after 'set'.",
    )
    parser.set_defaults(handler=cmd_show, all=False, reveal=False, filter=None)
    sub = parser.add_subparsers(dest="action", metavar="ACTION")

    p = sub.add_parser("path", help="where the .env is", parents=[common])
    p.set_defaults(handler=cmd_path)

    p = sub.add_parser(
        "show", help="all values that are set (secrets masked)", parents=[common]
    )
    p.add_argument("filter", nargs="?", help="only keys containing this text")
    p.add_argument("--all", action="store_true", help="also keys without a value")
    p.add_argument("--reveal", action="store_true", help="do not mask secrets")
    p.set_defaults(handler=cmd_show)

    p = sub.add_parser("get", help="one value", parents=[common])
    p.add_argument("key")
    p.add_argument("--reveal", action="store_true", help="do not mask secrets")
    p.set_defaults(handler=cmd_get)

    p = sub.add_parser("set", help="write one value", parents=[common])
    p.add_argument("key")
    p.add_argument("value")
    p.add_argument(
        "--force", action="store_true", help="also keys the template does not know"
    )
    p.set_defaults(handler=cmd_set, writes_env=True)


def mask(key, value, reveal=False, *, unicode=True):
    if reveal or not value or not is_secret(key):
        return value
    return MASK if unicode else ASCII_MASK


def _paths():
    from ...config import ANIWORLD_CONFIG_DIR

    directory = Path(ANIWORLD_CONFIG_DIR)
    return directory, directory / ".env"


def _template_keys():
    from dotenv import dotenv_values

    from ...env import CA_BUNDLE_ENV_VARS, ENV_TEMPLATE_PATH

    keys = (
        list(dotenv_values(ENV_TEMPLATE_PATH, interpolate=False))
        if ENV_TEMPLATE_PATH.exists()
        else []
    )
    return [*keys, *CA_BUNDLE_ENV_VARS]


def _values(env_path):
    from dotenv import dotenv_values

    if not env_path.exists():
        return {}
    return {k: (v or "") for k, v in dotenv_values(env_path, interpolate=False).items()}


def resolve_key(raw: str, known) -> str | None:
    key = raw.strip().upper().replace("-", "_")
    if key in known:
        return key
    prefixed = key if key.startswith("ANIWORLD_") else f"ANIWORLD_{key}"
    if prefixed in known:
        return prefixed
    return None


def cmd_path(ctx):
    directory, env_path = _paths()
    if ctx.json:
        ctx.out.json(
            {
                "config_dir": str(directory),
                "env": str(env_path),
                "exists": env_path.exists(),
            }
        )
    else:
        print(env_path, file=ctx.out.file)
    return EXIT_OK


def cmd_show(ctx):
    _, env_path = _paths()
    values = _values(env_path)
    keys = list(dict.fromkeys([*_template_keys(), *values]))
    wanted = (getattr(ctx.args, "filter", None) or "").upper()
    rows = []
    for key in keys:
        value = values.get(key, "")
        if not value and not ctx.args.all:
            continue
        if wanted and wanted not in key:
            continue
        rows.append((key, mask(key, value, ctx.args.reveal, unicode=ctx.out.unicode)))
    if ctx.json:
        ctx.out.json({"env": str(env_path), "values": dict(rows)})
        return EXIT_OK
    out = ctx.out
    out.print(out.text(("Config", "title"), out.sep(), (str(env_path), "muted")))
    table = out.table(
        ("Key", {"style": "key", "no_wrap": True}),
        ("Value", {"overflow": "fold"}),
        expand=False,
    )
    for key, value in rows:
        style = "faint" if value in (MASK, ASCII_MASK) else ""
        table.add_row(
            key, out.text((value, style)) if value else out.text(("–", "faint"))
        )
    out.print(table)
    hidden = sum(1 for k in keys if not values.get(k))
    if hidden and not ctx.args.all:
        out.hint(f"  {hidden} keys without a value hidden, see them with --all")
    return EXIT_OK


def _stdout_is_tty(stream) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def cmd_get(ctx):
    _, env_path = _paths()
    values = _values(env_path)
    known = set(_template_keys()) | set(values)
    key = resolve_key(ctx.args.key, known)
    if not key:
        raise UsageError(f"unknown key '{ctx.args.key}'")
    value = values.get(key, os.environ.get(key, ""))
    shown = mask(key, value, ctx.args.reveal, unicode=ctx.out.unicode)
    if shown != value and not ctx.json and not _stdout_is_tty(ctx.out.file):
        # A script reading the value would silently get the mask.
        raise Abort(
            f"{key} is a secret and stays masked when the output is not a terminal",
            EXIT_PROBLEM,
            f"Add --reveal to print it: aniworldplus config get {key} --reveal",
        )
    if ctx.json:
        ctx.out.json({"key": key, "value": shown, "set": bool(value)})
    else:
        print(shown, file=ctx.out.file)
    return EXIT_OK if value else EXIT_PROBLEM


def cmd_set(ctx):
    from ...env import (
        EnvValueError,
        check_env_entry,
        persist_env_values,
        quote_env_value,
    )

    _, env_path = _paths()
    values = _values(env_path)
    known = set(_template_keys()) | set(values)
    key = resolve_key(ctx.args.key, known)
    if not key:
        raw = ctx.args.key.strip().upper().replace("-", "_")
        if not ctx.args.force:
            raise UsageError(
                f"unknown key '{ctx.args.key}', add --force to write it anyway"
            )
        if not KEY_RE.match(raw):
            raise UsageError(
                f"'{ctx.args.key}' is not a valid key (A-Z, 0-9 and _ only)"
            )
        key = raw
    value = ctx.args.value
    if "${" in value:
        raise UsageError(
            "values with ${...} cannot be stored, python-dotenv would expand them"
        )
    try:
        check_env_entry(key, value)
    except EnvValueError as exc:
        raise UsageError(str(exc)) from None
    try:
        persist_env_values(env_path, {key: quote_env_value(value)})
    except EnvValueError as exc:
        raise UsageError(str(exc)) from None
    except OSError as exc:
        raise Abort(f"Could not write {env_path}: {exc.strerror or exc}") from exc
    shown = mask(key, value, unicode=ctx.out.unicode)
    if ctx.json:
        ctx.out.json({"ok": True, "key": key, "value": shown, "env": str(env_path)})
    else:
        ctx.out.success(f"{key} = {shown or '(empty)'}")
        ctx.out.hint(f"  saved in {env_path}; restart a running web UI to apply it")
    return EXIT_OK
