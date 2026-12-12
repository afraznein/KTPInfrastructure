"""Players hear about roster changes made over their heads (withdraw, removal,
hand-over), and captains hear when a vote opens. Ids here are made up."""
from dataclasses import replace

import pytest

from app import config, notify
from conftest import sign_in as staff_sign_in
from test_team_exit import team  # noqa: F401  (fixture)
from test_team_registration import (  # noqa: F401  (fixtures)
    CAPTAIN, NEW, PLAYER, cfg, post, sdb, sign_in)

STAFF = 218890328273321984


@pytest.fixture
def dms(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "notify_user",
                        lambda did, content: sent.append((did, content)) or True)
    return sent


# ── roster changes ───────────────────────────────────────────────────────
def test_a_removed_player_is_told(client, sdb, team, dms):
    assert post(client, "/register/player/remove", player_id=str(team["player"])).status_code == 303
    assert len(dms) == 1
    did, text = dms[0]
    assert did == PLAYER and "Alpha" in text and "took you off" in text


def test_a_second_remove_tells_nobody_again(client, sdb, team, dms):
    for _ in range(2):
        post(client, "/register/player/remove", player_id=str(team["player"]))
    assert [d for d, _ in dms] == [PLAYER]


def test_a_refused_remove_tells_nobody(client, sdb, team, dms):
    cap = sdb.one("SELECT id FROM lan_players WHERE discord_id=%s", CAPTAIN)["id"]
    post(client, "/register/player/remove", player_id=str(cap))
    assert dms == []


def test_withdraw_tells_every_player_but_the_captain(client, sdb, team, dms):
    assert post(client, "/register/withdraw", confirm_name="Alpha").status_code == 303
    assert [d for d, _ in dms] == [PLAYER]
    assert "withdrew **Alpha**" in dms[0][1]


def test_a_refused_withdraw_tells_nobody(client, sdb, team, dms):
    post(client, "/register/withdraw", confirm_name="alpha")
    assert dms == []


def test_the_new_captain_is_told_with_a_link(client, sdb, team, dms):
    assert post(client, "/register/captain", player_id=str(team["player"])).status_code == 303
    assert len(dms) == 1
    did, text = dms[0]
    assert did == PLAYER and "made you captain of **Alpha**" in text and "/register?src=discord" in text


def test_a_hand_over_that_did_not_land_tells_nobody(client, sdb, team, dms, monkeypatch):
    from app import team_exit
    monkeypatch.setattr(team_exit, "hand_over", lambda *a: None)
    post(client, "/register/captain", player_id=str(team["player"]))
    assert dms == []


def test_with_dms_off_a_roster_change_still_goes_through(client, sdb, team, monkeypatch):
    monkeypatch.setattr(notify, "settings", replace(notify.settings, discord_bot_token=""))
    assert post(client, "/register/withdraw", confirm_name="Alpha").status_code == 303
    assert sdb.count("lan_teams", edition=NEW) == 0


# ── a vote opens ─────────────────────────────────────────────────────────
@pytest.fixture
def staff(client, fake_db, monkeypatch):
    fake_db.state = {"poll_open": "0", "map_skip_poll_open": "0"}
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "nein"}])
    fake_db.add("FROM lan_players p", None)
    fake_db.add("SELECT v FROM lan_settings",
                lambda p: {"v": fake_db.state.get(p[0].split(":")[0], "0")})
    fake_db.add("SELECT id, name, tag, seed FROM lan_teams", [{"id": 7, "name": "A", "tag": "", "seed": None},
                                                              {"id": 9, "name": "B", "tag": "", "seed": None}])
    fake_db.add("SELECT id, name, tag FROM lan_teams", [{"id": 7, "name": "A", "tag": ""}])
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_bot_token="t"))
    sent = []
    monkeypatch.setattr(notify, "notify_captains",
                        lambda ids, content: sent.append((list(ids), content)) or len(ids))
    staff_sign_in(client, STAFF)
    client.sent = sent
    return client


def test_opening_the_seeding_vote_tells_each_seedable_captain(staff, fake_db):
    assert staff.post("/admin/poll/open", follow_redirects=False).status_code == 303
    (ids, text), = staff.sent
    assert ids == [7, 9] and "seeding vote" in text and "/poll?src=discord" in text


def test_opening_the_map_skip_vote_tells_each_captain_in_the_field(staff, fake_db):
    assert staff.post("/admin/mappoll/open", follow_redirects=False).status_code == 303
    (ids, text), = staff.sent
    assert ids == [7] and "map-skip vote" in text and "/mappoll?src=discord" in text


@pytest.mark.parametrize("path,key", [("/admin/poll/open", "poll_open"),
                                      ("/admin/mappoll/open", "map_skip_poll_open")])
def test_re_opening_an_open_vote_tells_nobody_again(staff, fake_db, path, key):
    fake_db.state[key] = "1"
    assert staff.post(path, follow_redirects=False).status_code == 303
    assert staff.sent == []


@pytest.mark.parametrize("path", ["/admin/poll/open", "/admin/mappoll/open"])
def test_with_dms_off_opening_a_vote_sends_nothing(staff, fake_db, monkeypatch, path):
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_bot_token=""))
    assert staff.post(path, follow_redirects=False).status_code == 303
    assert staff.sent == []
