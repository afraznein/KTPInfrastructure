"""/teams lists registrations staff have not approved yet in their own section:
name, tag and player count, never a roster, a Discord id or a staff note. A team
staff sent back stays off it, a withdrawn one is gone, and the waiting teams are
not counted as confirmed places. Discord ids here are made up."""
import re

import pytest

from test_team_registration import CAPTAIN, NEW, OLD, cfg, register, sdb, sign_in  # noqa: F401

TEAM = ("INSERT INTO lan_teams (edition, name, tag, seed, registered_by, registered_at, approved_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)")
PLAYER = ("INSERT INTO lan_players (edition, team_id, discord_id, display_name, steam_id, is_captain) "
          "VALUES (?, ?, ?, ?, ?, ?)")


def _waiting_section(page: str) -> str:
    assert 'id="waiting-h"' in page, "waiting section missing"
    return page.split('id="waiting-h"', 1)[1].split("</section>", 1)[0]


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _cap(cfg, monkeypatch, cap):  # noqa: F811
    cfg(team_cap=cap)
    from app import config, registration
    monkeypatch.setattr(config, "settings", registration.settings)


@pytest.fixture
def field(client, sdb, cfg, monkeypatch):  # noqa: F811
    """One staff-added team, one approved registration, one waiting through the real
    route, one waiting with three players, one sent back, and a past edition's waiting team."""
    _cap(cfg, monkeypatch, 12)
    sdb.execute(TEAM, (NEW, "Staff Side", "SS", 1, None, None, None))
    ok = sdb.execute(TEAM, (NEW, "Approved Ones", "AO", 2, 5001, "2027-01-01 09:00:00", "2027-01-02"))
    sdb.execute(PLAYER, (NEW, ok, 7001, "Visible Vic", "STEAM_0:0:70001", 1))
    sign_in(client, CAPTAIN, "cap")
    assert register(client, name="Fresh Five").status_code == 303
    client.cookies.clear()
    many = sdb.execute(TEAM, (NEW, "Many Hands", "MH", None, 5002, "2027-01-03 09:00:00", None))
    for i, nm in enumerate(["Secret Sam", "Hidden Hal", "Quiet Quinn"]):
        sdb.execute(PLAYER, (NEW, many, 8000 + i, nm, f"STEAM_0:1:8000{i}", int(i == 0)))
    back = sdb.execute(TEAM, (NEW, "Sent Back", "SB", None, 5003, "2027-01-04 09:00:00", None))
    sdb.execute("INSERT INTO lan_admin_audit (actor, action, target, old_value, new_value) "
                "VALUES (1, 'team_unapprove', ?, 'approved', 'pending: roster note for staff')",
                (f"team:{back}",))
    sdb.execute(TEAM, (OLD, "Last Year Waiting", "LY", None, 5004, "2026-01-01 09:00:00", None))
    return {"many": many, "back": back}


def test_waiting_teams_show_name_tag_and_count_only(client, field):
    page = client.get("/teams").text
    sec = _text(_waiting_section(page))
    assert "Fresh Five [ALP]" in sec
    assert "Many Hands [MH]" in sec and "3 players" in sec
    assert sec.count("Not confirmed") == 2
    # Registration order, oldest first.
    assert sec.index("Fresh Five") < sec.index("Many Hands")


def test_no_roster_or_private_field_of_a_waiting_team_leaks(client, field):
    page = client.get("/teams").text
    for absent in ("Secret Sam", "Hidden Hal", "Quiet Quinn", "STEAM_0:1:8000",
                   "roster note for staff", f"/team/{field['many']}", "cap</"):
        assert absent not in page, absent
    assert "Visible Vic" in page  # control: approved rosters still render


def test_sent_back_and_other_editions_are_left_out(client, field):
    page = client.get("/teams").text
    assert "Sent Back" not in page
    assert "Last Year Waiting" not in page
    assert "Approved Ones" in page and "Staff Side" in page  # control


def test_waiting_teams_are_not_counted_as_confirmed_places(client, field):
    head = _text(client.get("/teams").text.split('id="field"', 1)[1].split("</p>", 1)[0])
    # Four hold places under the cap; the sent-back team holds none; two are confirmed.
    assert "2 of 12 places confirmed, 2 waiting for approval, 8 left." in head


def test_approved_teams_are_not_in_the_waiting_section(client, field):
    sec = _waiting_section(client.get("/teams").text)
    assert "Approved Ones" not in sec and "Staff Side" not in sec


def test_withdrawn_team_disappears(client, sdb, field):
    sdb.execute("DELETE FROM lan_teams WHERE name='Fresh Five'")
    sec = _text(_waiting_section(client.get("/teams").text))
    assert "Fresh Five" not in sec and "Many Hands" in sec


def test_reapproved_team_moves_up(client, sdb, field):
    sdb.execute("UPDATE lan_teams SET approved_at='2027-01-05' WHERE id=?", (field["back"],))
    page = client.get("/teams").text
    assert "Sent Back" in page.split('id="waiting-h"', 1)[0]
    assert "Sent Back" not in _waiting_section(page)


def test_no_waiting_section_when_nobody_waits(client, sdb, cfg, monkeypatch):  # noqa: F811
    _cap(cfg, monkeypatch, 12)
    sdb.execute(TEAM, (NEW, "Only Team", "OT", 1, None, None, None))
    page = client.get("/teams").text
    assert 'id="waiting-h"' not in page
    assert "Only Team" in page
    assert "1 of 12 places confirmed, 11 left." in _text(page)


def test_only_waiting_teams_still_shows_them(client, sdb, cfg, monkeypatch):  # noqa: F811
    _cap(cfg, monkeypatch, None)
    sdb.execute(TEAM, (NEW, "Lonely Wait", "LW", None, 5009, "2027-01-01 09:00:00", None))
    page = client.get("/teams").text
    assert "No teams yet" not in page
    assert "Lonely Wait" in _waiting_section(page)
    assert "0 teams confirmed, 1 waiting for approval." in _text(page)
