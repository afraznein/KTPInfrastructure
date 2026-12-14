"""Staff download the check-in list with each player's team, the free-agent list and
both logs as CSV."""
import csv
import io

import pytest

from conftest import sign_in

STAFF = 218890328273321984


@pytest.fixture
def staff(client, fake_db):
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "s"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    fake_db.add("FROM lan_settings", None)
    sign_in(client, STAFF)
    return fake_db


def _rows(r):
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    return [dict(zip(rows[0], x)) for x in rows[1:]]


def test_the_checkin_export_names_each_players_team_last(client, staff):
    staff.add("FROM lan_players WHERE checked_in_at IS NOT NULL", [
        {"display_name": "bravo", "steam_id": "STEAM_0:1:2", "is_captain": 0, "team_id": 7},
        {"display_name": "alpha", "steam_id": "STEAM_0:1:1", "is_captain": 1, "team_id": 8}])
    staff.add("SELECT id, name FROM lan_teams WHERE edition", [{"id": 7, "name": "Seven"},
                                                              {"id": 8, "name": "=Eight"}])
    r = client.get("/admin/checkin.csv")
    head = next(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert head[-1] == "TEAM" and head[:7] == ["PLAYER", "HERE", "STATUS", "ROLE", "STEAM ID",
                                                "WEAPONS", "SRC"]
    rows = _rows(r)
    assert [(x["PLAYER"], x["TEAM"]) for x in rows] == [("alpha", "'=Eight"), ("bravo", "Seven")]


def test_the_clipboard_block_stays_team_free(client, staff):
    from app.routes import checkin_routes
    staff.add("FROM lan_players WHERE checked_in_at IS NOT NULL", [
        {"display_name": "alpha", "steam_id": "STEAM_0:1:1", "is_captain": 1, "team_id": 8}])
    assert checkin_routes._draft_pool() == [["alpha", "TRUE", "IN", "CAPTAIN", "STEAM_0:1:1", "", "SITE"]]


def test_the_free_agent_export_carries_what_staff_see(client, staff):
    staff.add("FROM lan_free_agents f WHERE", [
        {"id": 1, "discord_id": 42, "discord_name": "fa", "display_name": "@agent",
         "steam_id": "STEAM_0:0:9", "steam_verified_at": None, "show_steam": 0, "role": "rifle",
         "experience": "lots", "availability": "both days", "notes": "line one\nline two",
         "created_at": "2027-05-01 10:00:00"}])
    rows = _rows(client.get("/admin/export/free-agents.csv"))
    assert len(rows) == 1
    a = rows[0]
    assert (a["alias"], a["steam_id"], a["steam_shown_publicly"], a["role"]) == (
        "'@agent", "STEAM_0:0:9", "no", "rifle")
    assert a["notes"] == "line one\nline two" and a["discord_id"] == "42"


def test_the_result_log_export_is_the_whole_edition_not_the_pages_newest(client, staff):
    seen = []
    staff.add("SELECT * FROM lan_result_audit WHERE edition=%s ORDER BY id",
              lambda p: seen.append(p) or [
                  {"id": i, "scope": "schedule", "ref": "1", "action": "report", "prev_a": None,
                   "prev_b": None, "prev_winner": None, "prev_status": "scheduled", "new_a": 3,
                   "new_b": 1, "new_winner": 101, "new_status": "final", "actor": STAFF,
                   "created_at": f"2027-06-12 10:{i % 60:02d}:00"} for i in range(1, 251)])
    staff.add("FROM lan_schedule m", [{"id": 1, "round": 1, "a_name": "Team 1", "b_name": "Team 2",
                                       "team_a_id": 101, "team_b_id": 102}])
    staff.add("FROM lan_bracket", [])
    staff.add("SELECT id, name FROM lan_teams", [{"id": 101, "name": "Team 1"}])
    staff.add("SELECT discord_id, display_name FROM lan_players WHERE discord_id IN",
              [{"discord_id": STAFF, "display_name": "desk"}])
    rows = _rows(client.get("/admin/export/results-log.csv"))
    assert len(rows) == 250 and seen and "LIMIT" not in str(seen)
    assert rows[0]["id"] == "1" and rows[-1]["id"] == "250"
    assert (rows[0]["match"], rows[0]["by"], rows[0]["now_winner"], rows[0]["now_a"]) == (
        "R1: Team 1 v Team 2", "desk", "Team 1", "3")


def test_the_staff_log_export_follows_the_pages_filter(client, staff):
    seen = []
    staff.add("FROM lan_admin_audit WHERE action=%s ORDER BY id",
              lambda p: seen.append(p) or [
                  {"id": 5, "actor": STAFF, "actor_name": "nein", "action": "player_paid",
                   "target": "player:12", "old_value": "unpaid", "new_value": "=paid",
                   "at": "2027-06-11 12:00:00"}])
    rows = _rows(client.get("/admin/export/staff-log.csv?action=player_paid"))
    assert seen == [("player_paid",)]
    assert (rows[0]["action"], rows[0]["target"], rows[0]["new_value"], rows[0]["by"]) == (
        "player_paid", "player:12", "'=paid", "nein")
    assert rows[0]["action_label"]


@pytest.mark.parametrize("path", ["/admin/export/free-agents.csv", "/admin/export/results-log.csv",
                                  "/admin/export/staff-log.csv", "/admin/checkin.csv"])
def test_the_exports_are_staff_only(client, fake_db, path):
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "s"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    sign_in(client, 155592212300824576)
    assert client.get(path).status_code == 403


def test_staff_home_and_each_page_link_their_export(client, staff):
    from pathlib import Path
    t = Path(__file__).resolve().parents[1] / "app" / "templates"
    home = (t / "admin.html").read_text(encoding="utf-8")
    for name in ("admin_export_free_agents", "admin_export_results_log", "admin_export_staff_log",
                 "admin_registration_csv"):
        assert f"url_for('{name}')" in home
    assert "admin_export_results_log" in (t / "admin_audit.html").read_text(encoding="utf-8")
    assert "admin_export_staff_log" in (t / "admin_audit.html").read_text(encoding="utf-8")
    assert "admin_export_free_agents" in (t / "admin_free_agents.html").read_text(encoding="utf-8")
