"""Everybody picks what their own download dialog starts with."""

import json
import re

import pytest

from aniworld_plus.web import db


def _config(client):
    page = client.get("/").get_data(as_text=True)
    found = re.search(r'id="site-config"[^>]*>(.*?)</script>', page, re.DOTALL)
    return json.loads(found.group(1))


@pytest.fixture
def signed_in(auth_app):
    db.create_user("boss", "a-long-password", role="admin")
    clients = {}
    for name in ("kim", "alex"):
        user = db.create_user(name, "a-long-password")
        client = auth_app.test_client()
        with client.session_transaction() as session:
            session.update(user_id=user, user_name=name, user_role="user")
        clients[name] = client
    return clients


def _save(client, **fields):
    page = client.get("/account").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]*)"', page).group(1)
    return client.post("/account/defaults", data={"csrf_token": token, **fields})


def test_only_the_own_dialog_changes(signed_in, tmp_path):
    before = _config(signed_in["alex"])
    path = db.add_custom_path("Films", str(tmp_path), "")
    assert _save(signed_in["kim"], language="German Sub", path=path).status_code == 302
    mine = _config(signed_in["kim"])
    assert (mine["DEFAULT_LANGUAGE"], mine["OWN_PATH_ID"]) == ("German Sub", path)
    other = _config(signed_in["alex"])
    assert other["DEFAULT_LANGUAGE"] == before["DEFAULT_LANGUAGE"]
    assert other["OWN_PATH_ID"] is None

    _save(signed_in["kim"], language="", path="")
    assert _config(signed_in["kim"]) == other


def test_unknown_choices_are_dropped(signed_in):
    _save(signed_in["kim"], language="<b>", path="999")
    assert _config(signed_in["kim"])["OWN_PATH_ID"] is None
    assert _config(signed_in["kim"])["DEFAULT_LANGUAGE"] != "<b>"


def test_it_needs_a_token_and_a_sign_in(signed_in, auth_app):
    answer = auth_app.test_client().post("/account/defaults", data={})
    assert answer.status_code == 302 and "/login" in answer.headers["Location"]
    auth_app.config["WTF_CSRF_ENABLED"] = True
    fields = {"language": "German Sub"}
    assert signed_in["kim"].post("/account/defaults", data=fields).status_code == 400
    assert _save(signed_in["kim"], **fields).status_code == 302
    assert _config(signed_in["kim"])["DEFAULT_LANGUAGE"] == "German Sub"


def test_without_accounts_nothing_changes(client):
    assert _config(client)["OWN_PATH_ID"] is None
