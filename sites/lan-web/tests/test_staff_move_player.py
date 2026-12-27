"""Staff move a player to another team: the roster row moves whole, so paid,
rules and Steam proof stay; the roster cap, the captain and the edition hold."""
from dataclasses import replace

import pytest

from app import registration
from test_identity_fixes import ADMIN, NEW, OLD, audit, cfg, field, post, row, sdb, staff  # noqa: F401


@pytest.fixture
def cap(monkeypatch):
    real = registration.terms

    def use(n):
        monkeypatch.setattr(registration, "terms", lambda: replace(real(), roster_max=n))
    return use


def _red(sdb):
    return sdb.one("SELECT id FROM lan_teams WHERE name='Red'")["id"]


def _proven(sdb, pid):
    sdb.conn.execute("UPDATE lan_players SET steam_verified_at='2027-01-02 00:00:00', "
                     "accepted_rules_at='2027-01-02 00:00:00', checked_in_at='2027-01-03 09:00:00' "
                     "WHERE id=?", (pid,))


def test_a_move_keeps_paid_rules_steam_and_check_in_and_is_logged(staff, sdb, field):
    pid, red = field["one"], _red(sdb)
    _proven(sdb, pid)
    before = row(sdb, pid)
    r = post(staff, "/admin/player/move", player_id=pid, team_id=red, is_sub=1)
    assert r.status_code == 303 and r.headers["location"].endswith(f"/admin/rosters#team-{red}")
    after = row(sdb, pid)
    assert after["team_id"] == red and after["is_sub"] == 1
    for kept in ("paid_at", "paid_by", "steam_id", "steam_verified_at", "accepted_rules_at",
                 "checked_in_at", "discord_id", "display_name"):
        assert after[kept] == before[kept], kept
    assert audit(sdb) == [(ADMIN, "player_move", f"player:{pid}", "one on =Blue=",
                           "one on Red as a substitute")]
    page = staff.get("/admin/rosters").text
    assert "Moved one from =Blue= to Red as a substitute." in page


def test_a_full_team_is_refused_and_nothing_moves(staff, sdb, field, cap):
    cap(1)
    pid = field["one"]
    r = post(staff, "/admin/player/move", player_id=pid, team_id=_red(sdb))
    assert r.status_code == 303 and row(sdb, pid)["team_id"] == field["blue"]
    assert audit(sdb) == []
    assert "Red has no free seat (1 max" in staff.get("/admin/rosters").text


def test_a_pending_invite_holds_a_seat(staff, sdb, field, cap):
    cap(2)
    red = _red(sdb)
    sdb.conn.execute("INSERT INTO lan_invites (edition, team_id, token_hash, label) VALUES (?,?,?,?)",
                     (NEW, red, "h", "sub"))
    post(staff, "/admin/player/move", player_id=field["one"], team_id=red)
    assert row(sdb, field["one"])["team_id"] == field["blue"] and audit(sdb) == []


def test_the_captain_is_not_moved(staff, sdb, field):
    pid = field["one"]
    sdb.conn.execute("UPDATE lan_players SET is_captain=1 WHERE id=?", (pid,))
    post(staff, "/admin/player/move", player_id=pid, team_id=_red(sdb))
    assert row(sdb, pid)["team_id"] == field["blue"] and audit(sdb) == []
    assert "Make someone else captain first" in staff.get("/admin/rosters").text


def test_a_past_editions_team_or_player_is_not_a_destination(staff, sdb, field):
    past_team = sdb.one("SELECT team_id FROM lan_players WHERE id=?", field["past"])["team_id"]
    post(staff, "/admin/player/move", player_id=field["one"], team_id=past_team)
    post(staff, "/admin/player/move", player_id=field["past"], team_id=field["blue"])
    assert row(sdb, field["one"])["team_id"] == field["blue"]
    assert row(sdb, field["past"])["team_id"] == past_team
    assert audit(sdb) == []


def test_the_same_team_is_not_a_move(staff, sdb, field):
    post(staff, "/admin/player/move", player_id=field["one"], team_id=field["blue"])
    assert audit(sdb) == []


def test_only_staff_can_move(client, sdb, field):
    from test_team_registration import OTHER, sign_in
    sign_in(client, OTHER)
    r = post(client, "/admin/player/move", player_id=field["one"], team_id=_red(sdb))
    assert r.status_code == 403 and row(sdb, field["one"])["team_id"] == field["blue"]


def test_the_rosters_page_offers_the_move_with_a_confirm(staff, sdb, field):
    page = staff.get("/admin/rosters").text
    assert 'action="http://testserver/admin/player/move"' in page
    form = page[page.index('action="http://testserver/admin/player/move"'):]
    assert "data-confirm=" in form[:400]


def test_the_seat_is_counted_again_inside_the_write(staff, sdb, field, cap, monkeypatch):
    # The page-time count said there was room; the write must still refuse a full team.
    cap(1)
    monkeypatch.setattr(registration, "roster_used", lambda team_id: 0)
    post(staff, "/admin/player/move", player_id=field["one"], team_id=_red(sdb))
    assert row(sdb, field["one"])["team_id"] == field["blue"] and audit(sdb) == []


def test_the_picker_marks_a_full_team(staff, sdb, field, cap):
    cap(1)
    page = staff.get("/admin/rosters").text
    assert f'<option value="{_red(sdb)}" data-name="Red" disabled>Red, full</option>' in page
