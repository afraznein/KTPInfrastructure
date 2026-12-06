"""A captain's invite tools: the link is easy to copy or share, each waiting
invite says when its link was made, the captain hears when a player accepts or
leaves, and a listed free agent is one click from an invite link. Ids here are
synthetic."""
import re

import pytest

from app import notify, team_exit
from app.routes import registration_routes
from conftest import prove_steam
from test_roster_window import PAST_CLOSE, lock_in, record
from test_free_agents import cfg, list_me, listed, sdb, team_id  # noqa: F401  (fixtures)
from test_team_registration import (CAPTAIN, OTHER, PLAYER, STEAM_B, STEAM_C, accept,
                                    make_invite, post, register, sign_in)


@pytest.fixture
def dms(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "notify_captains",
                        lambda team_ids, content: sent.append((list(team_ids), content)) or 1)
    return sent


def _links(page):
    return re.findall(r"/invite/([A-Za-z0-9_-]{20,})", page)


# ── copy, share and age ──────────────────────────────────────────────────
def test_a_new_link_comes_with_copy_and_share_buttons(client, sdb, cfg, team_id):
    assert post(client, "/register/invite", label="rifle").status_code == 303
    page = client.get("/register").text
    assert 'data-copy-from="invite-link-1"' in page and 'id="invite-link-1"' in page
    assert 'data-share-from="invite-link-1"' in page
    assert "invite_share.js" in page


def test_a_page_with_no_new_link_loads_no_share_script(client, sdb, cfg, team_id):
    assert "invite_share.js" not in client.get("/register").text


def test_each_waiting_invite_says_when_its_link_was_made(client, sdb, cfg, team_id):
    make_invite(client, label="rifle")
    assert "link made just now" in client.get("/register").text
    sdb.conn.execute("UPDATE lan_invites SET sent_at='2026-12-29 00:00:00'")
    assert "link made 3 days ago" in client.get("/register").text
    sdb.conn.execute("UPDATE lan_invites SET sent_at='2026-12-31 21:00:00'")
    assert "link made 3 h ago" in client.get("/register").text


# ── the captain hears about accept and leave ─────────────────────────────
def test_the_captain_is_told_when_a_player_accepts(client, sdb, cfg, team_id, dms):
    token = make_invite(client, label="rifle")
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token, alias="joiner").status_code == 303
    assert len(dms) == 1
    teams, text = dms[0]
    assert teams == [team_id] and "joiner" in text and "rifle" in text and "accepted" in text


def test_a_refused_accept_tells_the_captain_nothing(client, sdb, cfg, team_id, dms):
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token, accept_rules="").status_code == 400
    assert dms == []


def test_the_captain_is_told_when_a_player_leaves(client, sdb, cfg, team_id, dms, monkeypatch):
    monkeypatch.setattr(team_exit, "settings", registration_routes.settings)
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token, alias="joiner").status_code == 303
    dms.clear()
    assert post(client, "/register/leave", confirm="1").status_code == 303
    assert sdb.count("lan_players", discord_id=PLAYER) == 0
    assert len(dms) == 1 and dms[0][0] == [team_id]
    assert "joiner" in dms[0][1] and "left" in dms[0][1]


def test_a_markdown_alias_cannot_shape_the_dm(client, sdb, cfg, team_id, dms):
    token = make_invite(client)
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token, alias="[x](http://evil)").status_code == 303
    assert "[x](http://evil)" not in dms[0][1]


# ── inviting a listed free agent ─────────────────────────────────────────
def test_a_captain_sees_invite_to_my_team_on_each_card(client, sdb, cfg, listed, team_id):
    page = client.get("/free-agents").text
    assert "Invite to my team" in page
    assert f'name="agent_id" value="{listed["id"]}"' in page


@pytest.mark.parametrize("who", [None, OTHER])
def test_a_visitor_who_captains_nothing_sees_no_invite_button(client, sdb, cfg, listed, who):
    client.cookies.clear()
    if who:
        sign_in(client, who, "someone")
    assert "Invite to my team" not in client.get("/free-agents").text


def test_one_click_makes_an_invite_named_for_the_listing_and_shows_the_link(
        client, sdb, cfg, listed, team_id):
    r = post(client, "/register/invite/free-agent", agent_id=str(listed["id"]))
    assert r.status_code == 303 and r.headers["location"].endswith("/register")
    inv = sdb.one("SELECT * FROM lan_invites")
    assert (inv["team_id"], inv["label"], inv["is_sub"]) == (team_id, "lonewolf", 0)
    # The listing did not tick to show its SteamID, so the invite does not carry it.
    assert inv["steam_hint"] is None
    page = client.get("/register").text
    assert len(_links(page)) == 1 and "data-copy-from" in page
    assert "An invite to your team is waiting" in client.get("/free-agents").text


def test_a_listing_that_shows_its_steamid_passes_it_to_the_invite(client, sdb, cfg, team_id):
    sign_in(client, PLAYER, "fa")
    assert list_me(client, show_steam="1").status_code == 303
    aid = sdb.one("SELECT id FROM lan_free_agents")["id"]
    sign_in(client, CAPTAIN, "cap")
    assert post(client, "/register/invite/free-agent", agent_id=str(aid)).status_code == 303
    assert sdb.one("SELECT steam_hint FROM lan_invites")["steam_hint"] == STEAM_B


def test_the_free_agent_accepts_and_leaves_the_list(client, sdb, cfg, listed, team_id):
    assert post(client, "/register/invite/free-agent", agent_id=str(listed["id"])).status_code == 303
    token = _links(client.get("/register").text)[-1]
    sign_in(client, PLAYER, "discordname")
    assert accept(client, token, steam=STEAM_B, alias="lonewolf").status_code == 303
    client.cookies.clear()
    assert "lonewolf" not in client.get("/free-agents").text


def test_a_second_invite_for_the_same_listing_is_refused(client, sdb, cfg, listed, team_id):
    assert post(client, "/register/invite/free-agent", agent_id=str(listed["id"])).status_code == 303
    r = post(client, "/register/invite/free-agent", agent_id=str(listed["id"]))
    assert r.status_code == 400 and "already have an invite waiting" in r.text
    assert sdb.count("lan_invites") == 1


def test_a_full_roster_cannot_invite_a_free_agent(client, sdb, cfg, listed, team_id):
    cfg(roster_max=1)
    r = post(client, "/register/invite/free-agent", agent_id=str(listed["id"]))
    assert r.status_code == 400 and "roster is full" in r.text
    assert sdb.count("lan_invites") == 0
    assert "Invite to my team" not in client.get("/free-agents").text


def test_a_player_who_is_not_captain_cannot_invite_a_free_agent(client, sdb, cfg, listed, team_id):
    token = make_invite(client)
    sign_in(client, OTHER, "joiner")
    assert accept(client, token, steam=STEAM_C).status_code == 303
    r = post(client, "/register/invite/free-agent", agent_id=str(listed["id"]))
    assert r.status_code == 403
    assert sdb.count("lan_invites", label="lonewolf") == 0


def test_an_unknown_or_placed_listing_is_refused(client, sdb, cfg, listed, team_id):
    r = post(client, "/register/invite/free-agent", agent_id="99999")
    assert r.status_code == 400 and "no longer listed" in r.text
    sdb.conn.execute("UPDATE lan_free_agents SET edition='philly-2026'")
    r = post(client, "/register/invite/free-agent", agent_id=str(listed["id"]))
    assert r.status_code == 400 and sdb.count("lan_invites") == 0


def test_no_free_agent_invite_once_registration_closes(client, sdb, cfg, listed, team_id):
    cfg(registration_enabled=False)
    assert post(client, "/register/invite/free-agent",
                agent_id=str(listed["id"])).status_code == 400
    assert sdb.count("lan_invites") == 0


def test_a_free_agent_invite_follows_the_roster_window_not_registration(
        client, sdb, cfg, listed, team_id):
    record(sdb, rosters_lock_at=lock_in(30))
    cfg(registration_closes=PAST_CLOSE)
    assert "Invite to my team" in client.get("/free-agents").text
    assert post(client, "/register/invite/free-agent",
                agent_id=str(listed["id"])).status_code == 303
    assert sdb.count("lan_invites") == 1


def test_no_free_agent_invite_once_rosters_lock_even_with_registration_open(
        client, sdb, cfg, listed, team_id):
    record(sdb, rosters_lock_at=lock_in(-1))
    assert "Invite to my team" not in client.get("/free-agents").text
    r = post(client, "/register/invite/free-agent", agent_id=str(listed["id"]))
    assert r.status_code == 400 and "Rosters are locked" in r.text
    assert sdb.count("lan_invites") == 0


def test_a_stranger_cannot_invite(client, sdb, cfg, listed):
    client.cookies.clear()
    assert post(client, "/register/invite/free-agent", agent_id=str(listed["id"])).status_code == 401


# ── the anti-cheat client ────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/registration", "/register"])
def test_the_registration_pages_link_the_anticheat_client(client, sdb, cfg, team_id, path):
    page = client.get(path).text
    assert 'href="https://ktpleague.gg/client"' in page
    assert 'href="https://ktpleague.gg/getting-started"' in page
