"""Registration notifications, free-agent contact, the seat counter and the rules
acknowledgement, through the real routes against SQLite. Discord ids, handles
and SteamIDs here are synthetic."""
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app import auth, config, db, free_agents, notify, paid, registration
from app.routes import free_agent_routes, public, registration_routes
from conftest import prove_steam
from test_free_agents import FA_SCHEMA, list_me
from test_team_registration import (ADMIN, CAPTAIN, NEW, OLD, OTHER, PLAYER, STEAM_A, STEAM_B,
                                    STEAM_C, SqliteDB, accept, make_invite, post, register,
                                    sign_in)

MIG = Path(__file__).resolve().parent.parent / "migrations"
STAFF_CHANNEL = "123456789012345678"
HANDLE = "lonewolf_dc"


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    s.conn.executescript(FA_SCHEMA)
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    def apply(**kw):
        base = dict(edition=NEW, registration_enabled=True, registration_closes="",
                    roster_max=10, team_cap=None, entry_fee="", seats=108,
                    admin_discord_ids=frozenset({ADMIN}), discord_bot_token="",
                    registration_alert_channel_id=STAFF_CHANNEL)
        s = replace(config.settings, **{**base, **kw})
        for mod in (auth, registration, registration_routes, public, free_agents,
                    free_agent_routes, notify, paid):
            monkeypatch.setattr(mod, "settings", s)
    apply()
    return apply


@pytest.fixture
def relay(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "post_relay",
                        lambda channel, content, ping="": sent.append((channel, content)) or True)
    return sent


@pytest.fixture
def dms(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "_dm", lambda uid, content, token: sent.append((int(uid), content)))
    return sent


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# ── notifications ────────────────────────────────────────────────────────
def test_registering_a_team_alerts_the_staff_channel(client, sdb, cfg, relay):
    sign_in(client, CAPTAIN, "cap")
    assert register(client, name="Alpha").status_code == 303
    assert len(relay) == 1
    channel, content = relay[0]
    assert channel == STAFF_CHANNEL
    assert "Alpha" in content and "/admin/registration" in content


def test_a_refused_registration_alerts_nobody(client, sdb, cfg, relay):
    sign_in(client, CAPTAIN)
    assert register(client, accept_rules="").status_code == 400
    assert relay == []


def test_a_new_free_agent_alerts_the_staff_channel_once(client, sdb, cfg, relay):
    sign_in(client, PLAYER, HANDLE)
    assert list_me(client).status_code == 303
    assert len(relay) == 1 and relay[0][0] == STAFF_CHANNEL
    assert "lonewolf" in relay[0][1] and "/admin/free-agents" in relay[0][1]
    assert list_me(client, experience="four seasons").status_code == 303   # an edit is not news
    assert len(relay) == 1


def test_the_alert_channel_is_configurable(monkeypatch):
    monkeypatch.setenv("LAN_REGISTRATION_ALERT_CHANNEL_ID", "42")
    assert config.load().registration_alert_channel_id == "42"
    monkeypatch.delenv("LAN_REGISTRATION_ALERT_CHANNEL_ID")
    assert config.load().registration_alert_channel_id == config.load().feedback_channel_id


def _approve(client, sdb, approve=True):
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    sign_in(client, ADMIN, "staff")
    data = {"team_id": str(tid)}
    if approve:
        data["approve"] = "1"
    else:
        data["reason"] = "roster needs a sixth player"
    assert post(client, "/admin/registration/approve", **data).status_code == 303
    return tid


def test_approval_dms_do_nothing_without_a_bot_token(client, sdb, cfg, relay, dms):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    _approve(client, sdb)
    _approve(client, sdb, approve=False)
    assert dms == []
    assert notify.notify_user(CAPTAIN, "hello") is False
    assert sdb.one("SELECT approved_at FROM lan_teams")["approved_at"] is None


def test_without_a_token_captain_dms_skip_the_lookup_too(sdb, cfg, monkeypatch):
    looked = []
    monkeypatch.setattr(db, "query_one", lambda *a: looked.append(a))
    assert notify.notify_captains([1, 2], "hello") == 0
    assert looked == []


def test_approve_and_unapprove_dm_the_captain_once_a_token_is_set(client, sdb, cfg, relay, dms):
    cfg(discord_bot_token="token")
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    _approve(client, sdb)
    assert len(dms) == 1 and dms[0][0] == CAPTAIN and "approved" in dms[0][1]
    _approve(client, sdb, approve=False)
    assert len(dms) == 2 and "awaiting approval" in dms[1][1]


def _place(client, sdb):
    sign_in(client, PLAYER, HANDLE)
    assert list_me(client).status_code == 303
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    aid = sdb.one("SELECT id FROM lan_free_agents")["id"]
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    sign_in(client, ADMIN, "staff")
    assert post(client, "/admin/free-agents/place", agent_id=str(aid),
                team_id=str(tid)).status_code == 303
    assert sdb.count("lan_players", discord_id=PLAYER) == 1


def test_placement_dms_do_nothing_without_a_bot_token(client, sdb, cfg, relay, dms):
    _place(client, sdb)
    assert dms == []


def test_placement_dms_the_free_agent_and_the_captain_once_a_token_is_set(
        client, sdb, cfg, relay, dms):
    cfg(discord_bot_token="token")
    _place(client, sdb)
    assert sorted(uid for uid, _ in dms) == sorted([PLAYER, CAPTAIN])
    assert all("Alpha" in c or "lonewolf" in c for _, c in dms)


def test_a_failed_dm_never_breaks_the_staff_action(client, sdb, cfg, relay, monkeypatch):
    cfg(discord_bot_token="token")

    def boom(*a):
        raise OSError("discord is down")
    monkeypatch.setattr(notify, "_dm", boom)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    _approve(client, sdb)
    assert sdb.one("SELECT approved_at FROM lan_teams")["approved_at"]


def test_the_captain_page_says_when_the_team_is_approved(client, sdb, cfg, relay):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    assert "awaiting approval" in client.get("/register").text
    _approve(client, sdb)
    sign_in(client, CAPTAIN, "cap")
    page = client.get("/register").text
    assert "Staff approved this team" in page and "awaiting approval" not in page


# ── free-agent contact ───────────────────────────────────────────────────
@pytest.fixture
def listed(client, sdb, cfg, relay):
    sign_in(client, PLAYER, HANDLE)
    assert list_me(client).status_code == 303
    client.cookies.clear()


def test_signed_out_visitors_never_see_the_handle(client, sdb, cfg, listed):
    page = client.get("/free-agents").text
    assert "lonewolf" in page and HANDLE not in page


def test_a_signed_in_player_without_a_team_does_not_see_the_handle(client, sdb, cfg, listed):
    sign_in(client, OTHER, "other")
    assert HANDLE not in client.get("/free-agents").text


def test_a_player_who_is_not_a_captain_does_not_see_the_handle(client, sdb, cfg, listed):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, OTHER, "joiner")
    assert accept(client, token, steam=STEAM_C).status_code == 303
    assert HANDLE not in client.get("/free-agents").text


def test_last_editions_captain_does_not_see_the_handle(client, sdb, cfg, listed):
    t = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Old')", (OLD,))
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain, "
                "steam_id) VALUES (?,?,?, 'cap', 1, ?)", (OLD, t, CAPTAIN, STEAM_A))
    sign_in(client, CAPTAIN, "cap")
    assert HANDLE not in client.get("/free-agents").text


def test_a_captain_registered_this_edition_sees_the_handle_once_staff_approve(client, sdb, cfg,
                                                                              listed):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    assert HANDLE not in client.get("/free-agents").text
    sdb.execute("UPDATE lan_teams SET approved_at=CURRENT_TIMESTAMP")
    assert HANDLE in client.get("/free-agents").text


def test_staff_see_the_handle(client, sdb, cfg, listed):
    sign_in(client, ADMIN, "staff")
    assert HANDLE in client.get("/free-agents").text


def test_the_public_read_never_selects_the_handle(sdb, cfg, listed):
    assert "discord_name" not in free_agents.public_list()[0]
    assert free_agents.public_list(with_contact=True)[0]["discord_name"] == HANDLE


def test_the_form_tells_the_player_who_sees_their_handle(client, sdb, cfg):
    sign_in(client, PLAYER, HANDLE)
    prove_steam(client, STEAM_B)
    page = text(client.get("/free-agents/me").text)
    assert "captains of teams staff have approved for Philly 2027" in page
    assert "never on the public list" in page


# ── seats ────────────────────────────────────────────────────────────────
def test_the_seat_counter_counts_accepted_players_and_subs_but_not_waiting_invites(
        client, sdb, cfg, relay):
    t = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Old')", (OLD,))
    sdb.execute("INSERT INTO lan_players (edition, team_id, display_name) VALUES (?,?, 'x')", (OLD, t))
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303                # 1: the captain
    sub = make_invite(client, "sub", is_sub="1")
    make_invite(client, "waiting")                             # never accepted
    sign_in(client, PLAYER, "joiner")
    assert accept(client, sub).status_code == 303              # 2: an accepted sub
    assert sdb.count("lan_players", edition=NEW, is_sub=1) == 1
    assert registration.seats() == {"taken": 2, "total": 108, "full": False}
    client.cookies.clear()
    public = text(client.get("/registration").text)
    assert "2 confirmed players so far" in public and "The venue has 108 seats" in public
    sign_in(client, ADMIN, "staff")
    assert "2 confirmed players of 108 seats" in text(client.get("/admin/registration").text)


def test_the_public_counter_never_says_the_seats_are_gone(client, sdb, cfg, relay):
    """Seats are display-only: a team that brings subs rotates them through its six seats."""
    cfg(seats=1)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    client.cookies.clear()
    page = text(client.get("/registration").text)
    assert "1 confirmed player so far" in page
    assert "substitutes share their team's seats" in page
    assert "all seats are taken" not in page


def test_the_seat_total_is_config_and_defaults_to_the_venue(monkeypatch):
    monkeypatch.delenv("LAN_SEATS", raising=False)
    assert config.load().seats == 108
    monkeypatch.setenv("LAN_SEATS", "96")
    assert config.load().seats == 96


# ── rules acknowledgement ────────────────────────────────────────────────
def test_creating_a_team_without_the_box_is_refused(client, sdb, cfg, relay):
    sign_in(client, CAPTAIN, "cap")
    r = register(client, accept_rules="")
    assert r.status_code == 400 and "accept the event rules" in r.text
    assert sdb.count("lan_teams") == 0 and sdb.count("lan_players") == 0


def test_accepting_an_invite_without_the_box_is_refused(client, sdb, cfg, relay):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    r = accept(client, token, accept_rules="")
    assert r.status_code == 400 and "accept the event rules" in r.text
    assert sdb.count("lan_players", discord_id=PLAYER) == 0
    assert sdb.one("SELECT accepted_at FROM lan_invites")["accepted_at"] is None


def test_the_acceptance_time_is_stored_for_captain_and_invitee(client, sdb, cfg, relay):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token).status_code == 303
    rows = sdb.conn.execute("SELECT accepted_rules_at FROM lan_players").fetchall()
    assert len(rows) == 2 and all(r[0] for r in rows)


def test_both_forms_carry_the_box_the_rules_link_and_the_privacy_note(client, sdb, cfg, relay):
    sign_in(client, CAPTAIN, "cap")
    prove_steam(client, STEAM_A)
    page = client.get("/register").text
    assert 'name="accept_rules"' in page and re.search(r'href="[^"]*/rules"', page)
    assert "photos may be taken" in page and "What we keep" in page
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    prove_steam(client, STEAM_B)
    page = client.get(f"/invite/{token}").text
    assert 'name="accept_rules"' in page and "What we keep" in page


@pytest.fixture
def legacy(client, sdb, cfg, relay):
    """A player who registered before the box existed."""
    t = sdb.execute("INSERT INTO lan_teams (edition, name, registered_by) VALUES (?, 'Alpha', ?)",
                    (NEW, CAPTAIN))
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain, "
                "steam_id) VALUES (?,?,?, 'cap', 1, ?)", (NEW, t, CAPTAIN, STEAM_A))
    sign_in(client, CAPTAIN, "cap")


def test_a_legacy_player_is_asked_once_and_the_answer_sticks(client, sdb, legacy):
    assert "Please confirm once" in client.get("/register").text
    r = post(client, "/register/rules", accept_rules="")
    assert r.status_code == 400
    assert sdb.one("SELECT accepted_rules_at FROM lan_players")["accepted_rules_at"] is None
    assert post(client, "/register/rules", accept_rules="1").status_code == 303
    assert sdb.one("SELECT accepted_rules_at FROM lan_players")["accepted_rules_at"]
    assert "Please confirm once" not in client.get("/register").text


def test_a_second_acknowledgement_keeps_the_first_time(client, sdb, legacy):
    sdb.execute("UPDATE lan_players SET accepted_rules_at='2026-12-01 10:00:00'")
    assert "Please confirm once" not in client.get("/register").text
    assert post(client, "/register/rules", accept_rules="1").status_code == 303
    assert sdb.one("SELECT accepted_rules_at FROM lan_players")["accepted_rules_at"] == \
        "2026-12-01 10:00:00"


def test_acknowledging_works_after_registration_closes(client, sdb, cfg, legacy):
    cfg(registration_closes="2020-01-01T00:00:00+00:00")
    assert post(client, "/register/rules", accept_rules="1").status_code == 303
    assert sdb.one("SELECT accepted_rules_at FROM lan_players")["accepted_rules_at"]


def test_acknowledging_needs_a_roster_seat(client, sdb, cfg):
    sign_in(client, OTHER)
    assert post(client, "/register/rules", accept_rules="1").status_code == 403
    client.cookies.clear()
    assert post(client, "/register/rules", accept_rules="1").status_code == 401


def test_the_migration_adds_a_nullable_column():
    f = MIG / "0026_rules_acceptance.sql"
    assert "ADD COLUMN accepted_rules_at TIMESTAMP NULL" in f.read_text(encoding="utf-8")
    assert b"\r" not in f.read_bytes()
