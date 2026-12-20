"""Staff make an invite link for a team and set or clear a player's substitute
mark, through the real routes against SQLite."""
from dataclasses import replace

import pytest

from app import registration
from test_identity_fixes import ADMIN, NEW, audit, cfg, field, post, row, sdb, staff  # noqa: F401


@pytest.fixture
def rosters_open(monkeypatch):
    monkeypatch.setattr(registration, "roster_status", lambda now=None: {"open": True, "reason": ""})


def _invites(sdb):
    return [tuple(r) for r in sdb.conn.execute(
        "SELECT team_id, label, steam_hint, is_sub, created_by, edition FROM lan_invites ORDER BY id")]


def test_staff_make_an_invite_the_captains_flow_accepts(staff, sdb, field, rosters_open):
    blue = field["blue"]
    r = post(staff, "/admin/team/invite", team_id=blue, label="ringer", steam_hint="STEAM_0:1:77777",
             is_sub=1)
    assert r.status_code == 303 and r.headers["location"].endswith(f"/admin/rosters#team-{blue}")
    assert _invites(sdb) == [(blue, "ringer", "STEAM_0:1:77777", 1, ADMIN, NEW)]
    assert audit(sdb) == [(ADMIN, "team_invite", f"team:{blue}", None,
                           "ringer on =Blue= as a substitute")]
    page = staff.get("/admin/rosters").text
    assert "Invite link for ringer on =Blue=" in page
    token = page.split("/invite/", 1)[1].split("<", 1)[0]
    assert registration.invite_by_token(token)["label"] == "ringer"
    # Shown once: the next load has no link.
    assert "/invite/" not in staff.get("/admin/rosters").text


def test_an_invite_is_refused_while_rosters_are_locked(staff, sdb, field, monkeypatch):
    monkeypatch.setattr(registration, "roster_status",
                        lambda now=None: {"open": False, "reason": "Rosters are locked."})
    post(staff, "/admin/team/invite", team_id=field["blue"], label="ringer")
    assert _invites(sdb) == [] and audit(sdb) == []
    assert "Rosters are locked. An invite link could not be accepted now" in \
        staff.get("/admin/rosters").text


def test_the_invite_form_is_replaced_by_a_note_once_rosters_lock(staff, sdb, field, monkeypatch):
    monkeypatch.setattr(registration, "roster_status",
                        lambda now=None: {"open": False, "reason": "Rosters are locked."})
    page = staff.get("/admin/rosters").text
    assert "/admin/team/invite" not in page and "Make invite link</button>" not in page
    assert "Rosters are locked. Invite links cannot be accepted now; use Add player instead." in page
    assert "Add player</button>" in page


def test_the_invite_form_shows_while_rosters_are_open(staff, sdb, field, rosters_open):
    page = staff.get("/admin/rosters").text
    assert "/admin/team/invite" in page and "Invite links cannot be accepted now" not in page


def test_an_invite_is_refused_on_a_full_team(staff, sdb, field, rosters_open, monkeypatch):
    real = registration.terms
    monkeypatch.setattr(registration, "terms", lambda: replace(real(), roster_max=1))
    post(staff, "/admin/team/invite", team_id=field["blue"], label="ringer")
    assert _invites(sdb) == [] and audit(sdb) == []
    assert "=Blue= has no free seat (1 max" in staff.get("/admin/rosters").text


def test_an_invite_needs_a_name_and_a_team_in_this_edition(staff, sdb, field, rosters_open):
    past = sdb.one("SELECT team_id FROM lan_players WHERE id=?", field["past"])["team_id"]
    assert post(staff, "/admin/team/invite", team_id=field["blue"], label="  ").status_code == 303
    assert "Give the player a name" in staff.get("/admin/rosters").text
    assert post(staff, "/admin/team/invite", team_id=past, label="ringer").status_code == 303
    assert "That team is not in this edition." in staff.get("/admin/rosters").text
    assert _invites(sdb) == [] and audit(sdb) == []


def test_a_second_invite_for_the_same_name_is_refused(staff, sdb, field, rosters_open):
    post(staff, "/admin/team/invite", team_id=field["blue"], label="ringer")
    post(staff, "/admin/team/invite", team_id=field["blue"], label="ringer")
    assert len(_invites(sdb)) == 1 and len(audit(sdb)) == 1
    assert "already has an invite waiting for ringer" in staff.get("/admin/rosters").text


def test_the_sub_mark_is_set_and_cleared_and_logged(staff, sdb, field):
    pid = field["one"]
    r = post(staff, "/admin/player/sub", player_id=pid, sub=1)
    assert r.status_code == 303 and r.headers["location"].endswith(f"#team-{field['blue']}")
    assert row(sdb, pid)["is_sub"] == 1
    assert "one on =Blue= is now a substitute." in staff.get("/admin/rosters").text
    post(staff, "/admin/player/sub", player_id=pid, sub=0)
    assert row(sdb, pid)["is_sub"] == 0
    assert audit(sdb) == [(ADMIN, "player_sub", f"player:{pid}", "starter", "substitute"),
                          (ADMIN, "player_sub", f"player:{pid}", "substitute", "starter")]


def test_a_repeated_sub_click_changes_nothing(staff, sdb, field):
    pid = field["one"]
    post(staff, "/admin/player/sub", player_id=pid, sub=1)
    post(staff, "/admin/player/sub", player_id=pid, sub=1)
    assert row(sdb, pid)["is_sub"] == 1 and len(audit(sdb)) == 1
    assert "one is already a substitute." in staff.get("/admin/rosters").text


def test_a_captain_is_not_made_a_substitute(staff, sdb, field):
    pid = field["one"]
    sdb.conn.execute("UPDATE lan_players SET is_captain=1 WHERE id=?", (pid,))
    post(staff, "/admin/player/sub", player_id=pid, sub=1)
    assert row(sdb, pid)["is_sub"] == 0 and audit(sdb) == []
    assert "a captain cannot also be a substitute" in staff.get("/admin/rosters").text


def test_a_past_editions_player_is_not_touched(staff, sdb, field):
    assert post(staff, "/admin/player/sub", player_id=field["past"], sub=1).status_code == 303
    assert row(sdb, field["past"])["is_sub"] == 0 and audit(sdb) == []
    assert "That player is not on a roster in this edition." in staff.get("/admin/rosters").text


@pytest.mark.parametrize("path,data", [("/admin/team/invite", {"team_id": 1, "label": "x"}),
                                       ("/admin/player/sub", {"player_id": 1, "sub": 1})])
def test_only_staff_may_use_them(client, sdb, field, path, data):
    r = client.post(path, data=data, follow_redirects=False)
    assert r.status_code in (401, 403) or (r.status_code in (302, 303)
                                           and "/admin/rosters" not in r.headers["location"])
    assert _invites(sdb) == [] and audit(sdb) == []
