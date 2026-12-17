"""CLI hardening: secrets, the API client, .env writes and terminal output."""

import re

import pytest
from dotenv import dotenv_values

from aniworld import arguments
from aniworld.env import ENV_TEMPLATE_PATH
from aniworld.secrets_policy import is_secret

SECRET_WORDS = ("TOKEN", "SECRET", "PASS", "KEY")


def _secret_template_keys():
    keys = dotenv_values(ENV_TEMPLATE_PATH, interpolate=False)
    return [k for k in keys if any(word in k for word in SECRET_WORDS)]


def test_template_has_secret_keys_to_check():
    assert "ANIWORLD_API_KEY" in _secret_template_keys()


def test_every_secret_template_key_is_masked_in_the_debug_dump(monkeypatch, capsys):
    keys = _secret_template_keys()
    for index, key in enumerate(keys):
        monkeypatch.setenv(key, f"leak-{index}-value")
    arguments._print_startup_environment()
    err = capsys.readouterr().err
    assert "leak-" not in err
    for key in keys:
        assert is_secret(key)
        assert re.search(rf"^{key}=XXXXXXXX$", err, re.MULTILINE)


def test_is_secret_is_shared_with_config_command():
    from aniworld.cli.commands import config

    assert config.is_secret is is_secret
    assert is_secret("anIWorld_api_key")
    assert is_secret("ANIWORLD_WEBHOOK_URL")
    assert not is_secret("ANIWORLD_LANGUAGE")


@pytest.mark.parametrize("key", ["ANIWORLD_LANGUAGE", "ANIWORLD_PROVIDER"])
def test_plain_settings_stay_readable(monkeypatch, capsys, key):
    monkeypatch.setenv(key, "visible")
    arguments._print_startup_environment()
    assert f"{key}='visible'" in capsys.readouterr().err
