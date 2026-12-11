"""A captain whose DMs are being refused is told so on their own page, and a
free agent's Discord name follows them when they rename. Ids are made up."""
from dataclasses import replace

import pytest
from fastapi.responses import RedirectResponse

from app import auth, db, free_agents, notify
from app.routes import auth_routes, registration_routes
from test_registration_path import upcoming  # noqa: F401
from test_team_registration import CAPTAIN, sdb, sign_in, register  # noqa: F401

USER = 100000000000000777


def _captain(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303


def test_a_refused_dm_shows_on_the_captains_page(client, sdb, upcoming, monkeypatch):
    seen = []
    monkeypatch.setattr(notify, "last_failure",
                        lambda did, hours=48: seen.append(did) or {"failed_at": "2027-01-01 10:00:00"})
    _captain(client)
    page = client.get("/register").text
    assert seen == [CAPTAIN]
    assert 'id="dm-failed"' in page and "allow direct messages" in page


def test_no_note_when_nothing_was_refused(client, sdb, upcoming, monkeypatch):
    monkeypatch.setattr(notify, "last_failure", lambda did, hours=48: None)
    _captain(client)
    assert 'id="dm-failed"' not in client.get("/register").text


def test_last_failure_reads_nothing_when_the_table_cannot_be_read(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no table")
    monkeypatch.setattr(db, "query_one", boom)
    assert notify.last_failure(USER) is None


def test_last_failure_asks_for_this_person_inside_the_window(monkeypatch):
    calls = []
    monkeypatch.setattr(db, "query_one", lambda sql, p=None: calls.append((sql, p)) or None)
    notify.last_failure(USER, hours=12)
    sql, params = calls[0]
    assert "lan_dm_failures" in sql and "ORDER BY id DESC" in sql and params == (USER, 12)


def test_refresh_name_updates_this_editions_listing(monkeypatch):
    writes = []
    monkeypatch.setattr(db, "execute", lambda sql, p=None: writes.append((sql, p)))
    free_agents.refresh_name(USER, "  new   name ")
    sql, params = writes[0]
    assert sql.startswith("UPDATE lan_free_agents SET discord_name=")
    assert params == ("new name", USER, free_agents.settings.edition, "new name")


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_refresh_name_writes_nothing_for_a_blank_name(monkeypatch, blank):
    writes = []
    monkeypatch.setattr(db, "execute", lambda sql, p=None: writes.append(sql))
    free_agents.refresh_name(USER, blank)
    assert writes == []


def test_refresh_name_never_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(db, "execute", boom)
    free_agents.refresh_name(USER, "x")


def test_signing_in_refreshes_the_free_agent_name(client, monkeypatch):
    async def authorize_access_token(request):
        return {"access_token": "t"}

    class _Resp:
        def json(self):
            return {"id": str(USER), "global_name": "renamed"}

    async def get(path, token=None):
        return _Resp()

    async def authorize_redirect(request, redirect_uri, **kw):
        return RedirectResponse("https://discord.test/authorize")

    monkeypatch.setattr(auth_routes, "settings", replace(auth_routes.settings, discord_client_id="1"))
    monkeypatch.setattr(auth.oauth.discord, "authorize_redirect", authorize_redirect)
    monkeypatch.setattr(auth.oauth.discord, "authorize_access_token", authorize_access_token)
    monkeypatch.setattr(auth.oauth.discord, "get", get)
    seen = []
    monkeypatch.setattr(free_agents, "refresh_name", lambda did, name: seen.append((did, name)))
    client.get("/login", follow_redirects=False)
    client.get("/auth/callback", follow_redirects=False)
    assert seen == [(USER, "renamed")]
