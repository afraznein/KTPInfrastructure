"""Registration says what actually went wrong, and its limits hold under a race."""
import pymysql
import pytest

from app import db, registration
from app.routes import auth_routes, extras_routes, poll_routes, stations_routes
from test_team_registration import (CAPTAIN, OTHER, PLAYER, STEAM_A, STEAM_B, STEAM_C,  # noqa: F401
                                    accept, cfg, make_invite, post, register, sdb, sign_in)


# ── integrity_cause ──────────────────────────────────────────────────────
@pytest.mark.parametrize("msg,cause", [
    ("Duplicate entry 'x-Alpha' for key 'lan_teams.uq_lan_teams_edition_name'", "name"),
    ("Duplicate entry 'x-1' for key 'lan_players.uq_lan_players_edition_discord'", "discord"),
    ("Duplicate entry 'x-1:5' for key 'lan_players.uq_lan_players_edition_steam'", "steam"),
    ("Duplicate entry '4' for key 'lan_players.uq_lan_players_invite'", "invite"),
    ("Duplicate entry '4' for key 'uq_lan_teams_edition_name'", "name"),   # MySQL 5.7 form
    ("Duplicate entry 'h' for key 'lan_invites.uq_lan_invites_token'", "invite"),
    ("Duplicate entry '1' for key 'PRIMARY'", "other"),
])
def test_integrity_cause_reads_the_key(msg, cause):
    assert db.integrity_cause(pymysql.err.IntegrityError(1062, msg)) == cause


def test_integrity_cause_knows_a_foreign_key():
    assert db.integrity_cause(pymysql.err.IntegrityError(1451, "Cannot delete")) == "foreign_key"


# ── register ─────────────────────────────────────────────────────────────
def test_a_database_outage_is_not_reported_as_a_taken_name(client, sdb, cfg, monkeypatch):
    sign_in(client, CAPTAIN, "cap")

    def down(_stmts):
        raise pymysql.err.OperationalError(2003, "Can't connect")

    monkeypatch.setattr(db, "execute_all", down)
    with pytest.raises(pymysql.err.OperationalError):
        register(client)


def test_a_taken_name_is_still_reported_as_one(client, sdb, cfg):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    sign_in(client, OTHER, "other")
    r = register(client, steam=STEAM_B)
    assert r.status_code == 400 and "already registered" in r.text


def test_a_double_submit_says_you_are_on_a_roster_not_name_taken(client, sdb, cfg, monkeypatch):
    """The second request passes the my_player check before the first commits."""
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    monkeypatch.setattr(registration, "my_player", lambda _me: None)
    monkeypatch.setattr(registration, "steam_taken", lambda _s: False)
    r = register(client, name="Beta")
    assert r.status_code == 400
    assert "already on a" in r.text and "already registered" not in r.text


def test_the_team_cap_holds_inside_the_write(client, sdb, cfg, monkeypatch):
    """Even if the early count is raced past, the INSERT ... SELECT adds nothing."""
    cfg(team_cap=1)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    monkeypatch.setattr(registration, "team_cap_reached", lambda: False)
    sign_in(client, OTHER, "other")
    r = register(client, name="Beta", steam=STEAM_B)
    assert r.status_code == 400 and "full" in r.text
    assert sdb.count("lan_teams") == 1 and sdb.count("lan_players") == 1


def test_the_team_cap_lock_is_taken_only_with_a_cap(cfg):
    cfg(team_cap=None)
    assert registration.team_cap_lock() == []
    cfg(team_cap=4)
    [(sql, _)] = registration.team_cap_lock()
    assert sql.endswith("FOR UPDATE")


def test_the_roster_max_holds_inside_the_write(client, sdb, cfg, monkeypatch):
    cfg(roster_max=2)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    make_invite(client, "one")
    monkeypatch.setattr(registration, "roster_used", lambda _t: 0)
    r = post(client, "/register/invite", label="two")
    assert r.status_code == 400 and "roster is full" in r.text
    assert sdb.count("lan_invites") == 1


def test_an_invite_accept_racing_a_steam_id_names_the_steam_id(client, sdb, cfg, monkeypatch):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    monkeypatch.setattr(registration, "steam_taken", lambda _s: False)
    real = db.execute_all

    def steam_key_fires(stmts):
        raise pymysql.err.IntegrityError(
            1062, "Duplicate entry 'x' for key 'lan_players.uq_lan_players_edition_steam'")

    monkeypatch.setattr(db, "execute_all", steam_key_fires)
    sign_in(client, PLAYER, "p")
    r = accept(client, token)
    assert r.status_code == 400 and "SteamID is already on a roster" in r.text
    monkeypatch.setattr(db, "execute_all", real)


# ── a denied Discord sign-in ─────────────────────────────────────────────
def test_a_denied_discord_sign_in_lands_on_a_page_that_says_so(client, monkeypatch):
    from authlib.integrations.base_client.errors import OAuthError

    async def denied(_request):
        raise OAuthError(error="access_denied")

    monkeypatch.setattr(auth_routes.auth.oauth.discord, "authorize_access_token", denied)
    r = client.get("/auth/callback?error=access_denied", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].endswith("/me?signin=failed")
    page = client.get(r.headers["location"])
    assert page.status_code == 200 and "Discord sign-in did not complete" in page.text


def test_a_discord_error_body_is_not_a_500(client, monkeypatch):
    async def token(_request):
        return {"access_token": "t"}

    class Refused:
        def json(self):
            return {"message": "401: Unauthorized", "code": 0}

    async def get(path, token=None):
        return Refused()

    monkeypatch.setattr(auth_routes.auth.oauth.discord, "authorize_access_token", token)
    monkeypatch.setattr(auth_routes.auth.oauth.discord, "get", get)
    r = client.get("/auth/callback", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/me?signin=failed")
    assert "discord_id" not in r.headers.get("set-cookie", "")


@pytest.mark.parametrize("step", ["token", "profile"])
def test_discord_unreachable_during_sign_in_is_not_a_500(client, monkeypatch, step):
    import httpx

    async def token(_request):
        if step == "token":
            raise httpx.ConnectError("connection refused")
        return {"access_token": "t"}

    async def get(path, token=None):
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(auth_routes.auth.oauth.discord, "authorize_access_token", token)
    monkeypatch.setattr(auth_routes.auth.oauth.discord, "get", get)
    r = client.get("/auth/callback", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/me?signin=failed")
    assert "Discord sign-in did not complete" in client.get(r.headers["location"]).text


# ── form integers ────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw", ["x", "1.5", "\u0663", ""])
def test_station_sort_order_junk_is_zero_not_a_500(raw):
    assert stations_routes._fields({"label": "L", "sort_order": raw})[-1] == 0


def test_stream_sort_order_junk_is_zero_not_a_500():
    assert stations_routes._stream_fields({"label": "L", "url": "u", "sort_order": "x"})[-1] == 0


def test_the_poll_refuses_a_junk_rank_with_a_400(client, fake_db, monkeypatch):
    from conftest import sign_in as si
    ident = {"player_id": 1, "discord_id": 5, "discord_name": "c", "display_name": "c",
             "steam_id": "STEAM_0:0:1", "is_captain": 1, "team_id": 3,
             "team_name": "T", "team_tag": "T", "seed": 1}
    fake_db.add("FROM lan_players p", ident)
    monkeypatch.setattr(poll_routes.seeding, "poll_is_open", lambda: True)
    si(client, 5)
    r = client.post("/poll", data={"rank_4": "x"}, follow_redirects=False)
    assert r.status_code == 400


def test_the_award_form_reads_sort_order_through_parse(client, fake_db, monkeypatch):
    from conftest import sign_in as si
    monkeypatch.setattr(extras_routes.auth, "require_admin", lambda _r: 1)
    si(client, 5)
    r = client.post("/admin/awards/add", data={"title": "MVP", "sort_order": "\u0663"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert fake_db.writes[0][1][4] == 0
