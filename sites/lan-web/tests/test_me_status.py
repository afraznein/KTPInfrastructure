"""/me as the player's status page, and paid marks on the captain's roster.

A player sees their team (linked) and whether staff approved it, the SteamID on
file, their own paid mark with the payment note, check-in, and what is still
owed. A captain sees each player's paid mark; a player sees only their own.
Ids here are synthetic."""
import re

import pytest

from app import paid
from app.routes import auth_routes
from test_free_agents import cfg as fa_cfg, list_me, sdb  # noqa: F401  (fixtures)
from test_team_registration import (ADMIN, CAPTAIN, OTHER, PLAYER, STEAM_A, STEAM_B, accept,
                                    make_invite, register, sign_in)


@pytest.fixture
def cfg(fa_cfg, monkeypatch):
    def apply(**kw):
        fa_cfg(**kw)
        from app.routes import registration_routes
        for mod in (auth_routes, paid):
            monkeypatch.setattr(mod, "settings", registration_routes.settings)
    apply()
    return apply


@pytest.fixture
def team(client, sdb, cfg):
    """A registered team with its captain and one accepted player; PLAYER signed in."""
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam=STEAM_A).status_code == 303
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token, steam=STEAM_B, alias="joiner").status_code == 303
    t = sdb.one("SELECT id FROM lan_teams")
    return {"id": t["id"],
            "captain": sdb.one("SELECT id FROM lan_players WHERE discord_id=?", CAPTAIN)["id"],
            "player": sdb.one("SELECT id FROM lan_players WHERE discord_id=?", PLAYER)["id"]}


def _me(client):
    r = client.get("/me")
    assert r.status_code == 200
    return r.text


# ── /me ──────────────────────────────────────────────────────────────────
def test_me_links_the_team_and_says_it_awaits_approval(client, sdb, cfg, team):
    page = _me(client)
    assert re.search(rf'href="[^"]*/team/{team["id"]}"', page)
    assert "Awaiting staff approval" in page
    assert "Manage registration" in page and re.search(r'href="[^"]*/register"', page)


def test_me_says_approved_once_staff_approve(client, sdb, cfg, team):
    sdb.conn.execute("UPDATE lan_teams SET approved_at='2027-01-01 00:00:00', approved_by=?", (ADMIN,))
    page = _me(client)
    assert "Approved" in page and "Awaiting staff approval" not in page


def test_me_shows_the_steamid_on_file_and_how_it_was_set(client, sdb, cfg, team):
    page = _me(client)
    assert STEAM_B in page and "confirmed by Steam sign-in" in page
    sdb.conn.execute("UPDATE lan_players SET steam_verified_at=NULL WHERE id=?", (team["player"],))
    assert "entered by staff" in _me(client)


def test_me_shows_my_paid_mark_and_the_payment_note(client, sdb, cfg, team):
    page = _me(client)
    assert "Not paid yet" in page and "Payment details to come." in page
    sdb.conn.execute("UPDATE lan_players SET paid_at='2027-01-02 10:00:00', paid_by=? WHERE id=?",
                     (ADMIN, team["player"]))
    cfg(payment_info="Pay at the desk on Friday.")
    page = _me(client)
    assert re.search(r'class="me-ok">Paid<', page) and "Pay at the desk on Friday." in page


def test_me_never_shows_a_teammates_paid_mark(client, sdb, cfg, team):
    # The captain has paid, this player has not: /me speaks only of this player.
    sdb.conn.execute("UPDATE lan_players SET paid_at='2027-01-02 10:00:00', paid_by=? WHERE id=?",
                     (ADMIN, team["captain"]))
    page = _me(client)
    assert "Not paid yet" in page and 'class="me-ok">Paid<' not in page


def test_me_asks_for_the_rules_when_they_are_owed(client, sdb, cfg, team):
    assert "One thing before the event" not in _me(client)
    sdb.conn.execute("UPDATE lan_players SET accepted_rules_at=NULL WHERE id=?", (team["player"],))
    assert "One thing before the event" in _me(client)


def test_me_shows_check_in(client, sdb, cfg, team, monkeypatch):
    from app.routes import checkin_routes
    assert "Opens at the event." in _me(client)
    monkeypatch.setattr(checkin_routes, "is_open", lambda: True)
    page = _me(client)
    assert "Not checked in yet" in page and re.search(r'href="[^"]*/checkin"', page)
    sdb.conn.execute("UPDATE lan_players SET checked_in_at='2027-06-12 22:42:00' WHERE id=?",
                     (team["player"],))
    assert 'class="me-ok">Checked in<' in _me(client)


def test_me_names_a_substitute(client, sdb, cfg, team):
    sdb.conn.execute("UPDATE lan_players SET is_sub=1 WHERE id=?", (team["player"],))
    assert "Substitute" in _me(client)


def test_me_tells_a_listed_free_agent_about_their_listing(client, sdb, cfg):
    sign_in(client, OTHER, "fa")
    assert list_me(client, alias="lonewolf").status_code == 303
    page = _me(client)
    assert "listed as a free agent" in page and "lonewolf" in page
    assert re.search(r'href="[^"]*/free-agents/me"', page)


# ── paid marks on /register (G20) ────────────────────────────────────────
def _paid_pills(page):
    return re.findall(r'<span class="pill (?:ok|warn)">(paid|unpaid)</span>', page)


def test_the_captain_sees_every_players_paid_mark(client, sdb, cfg, team):
    sdb.conn.execute("UPDATE lan_players SET paid_at='2027-01-02 10:00:00', paid_by=? WHERE id=?",
                     (ADMIN, team["captain"]))
    sign_in(client, CAPTAIN, "cap")
    assert sorted(_paid_pills(client.get("/register").text)) == ["paid", "unpaid"]


def test_a_player_sees_only_their_own_paid_mark(client, sdb, cfg, team):
    sdb.conn.execute("UPDATE lan_players SET paid_at='2027-01-02 10:00:00', paid_by=? WHERE id=?",
                     (ADMIN, team["captain"]))
    assert _paid_pills(client.get("/register").text) == ["unpaid"]


def test_the_roster_carries_the_payment_note(client, sdb, cfg, team):
    assert "Payment details to come." in client.get("/register").text
    cfg(payment_info="Pay at the desk on Friday.")
    assert "Pay at the desk on Friday." in client.get("/register").text


def test_a_failed_status_read_leaves_the_profile_page_up(client, sdb, cfg, team, monkeypatch):
    def broken(_ident):
        raise RuntimeError("db away")
    monkeypatch.setattr(auth_routes, "_status", broken)
    page = _me(client)
    assert "Your alias" in page and "Entry fee" not in page and "Not paid yet" not in page
