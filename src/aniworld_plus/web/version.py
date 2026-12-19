"""Resolve the version string shown in the navbar."""

from ..appinfo import get_version as _app_version


def get_version():
    """Installed package version, falling back to pyproject when run from source."""
    return _app_version() or ""
