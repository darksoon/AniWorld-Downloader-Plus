# ========================
# Nuitka project configuration
# ========================

# Basic flags
# nuitka-project: --static-libpython=no
# nuitka-project: --assume-yes-for-downloads
# nuitka-project: --python-flag=-m
# nuitka-project: --mode=app
# nuitka-project: --output-filename=AniWorldDownloader

# Niquests' resolvers and our provider extractors are loaded dynamically.
# nuitka-project: --include-package=urllib3.contrib
# nuitka-project: --include-package=aniworld_plus.extractors

# Include Patchright's Node-based browser installer driver.
# nuitka-project-set: patchright_driver = str(__import__("pathlib").Path(__import__("inspect").getfile(__import__("patchright"))).parent / "driver")
# nuitka-project: --include-raw-dir={patchright_driver}=patchright/driver

# Include data files/directories
# nuitka-project: --include-data-dir=src/aniworld_plus/web/templates=aniworld_plus/web/templates
# nuitka-project: --include-data-dir=src/aniworld_plus/web/static=aniworld_plus/web/static
# nuitka-project: --include-data-file=src/aniworld_plus/.env.example=aniworld_plus/.env.example
# nuitka-project: --include-data-file=src/aniworld_plus/ascii/ASCII.txt=aniworld_plus/ascii/ASCII.txt
# nuitka-project: --include-data-dir=src/aniworld_plus/aniskip/scripts=aniworld_plus/aniskip/scripts
# nuitka-project: --include-data-file=src/aniworld_plus/browsers.jsonl=aniworld_plus/browsers.jsonl

# Platform-specific flags
# nuitka-project-if: {OS} == "Darwin":
#    nuitka-project: --macos-app-name=AniWorld
#    nuitka-project: --macos-app-icon=src/aniworld_plus/nuitka/icon.webp
#    nuitka-project-if: {Arch} == "arm64" and not __import__("shutil").which("ccache"):
#       Nuitka's fallback ccache is Intel-only and can fail with ARM64-only Xcode tools.
#       nuitka-project: --disable-cache=ccache

# nuitka-project-if: {OS} == "Windows":
#    nuitka-project: --windows-icon-from-ico=src/aniworld_plus/nuitka/icon.webp

# ========================
# Python entrypoint
# ========================

import sys

from .cli import find_command

_HELP_FLAGS = ("-h", "--help")


def _classic():
    from .entry import aniworld

    return aniworld()


def _classic_help():
    """Classic usage plus the new commands, for --help and `aniworld help`."""
    from .ascii.logo import color_enabled, print_banner
    from .cli.helptext import print_overview

    if color_enabled():
        from .cli.versioninfo import local_version

        print_banner(local_version() or None)
        print()
    sys.argv[1:] = ["--help"]
    try:
        code = _classic()
    except SystemExit as exc:
        code = exc.code
    if code not in (0, None):
        return code
    print_overview()
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # `aniworld help` and `aniworld help queue`
    if argv[:1] == ["help"]:
        if len(argv) > 1 and find_command(argv[1:2]) == 0:
            argv = [argv[1], "--help"]
        else:
            return _classic_help()

    index = find_command(argv)
    if index is not None:
        from .cli import main as cli_main

        return cli_main(argv)

    if argv and all(word in _HELP_FLAGS for word in argv):
        return _classic_help()
    return _classic()


if __name__ == "__main__":
    sys.exit(main())
