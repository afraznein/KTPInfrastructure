"""Staff download the group schedule with results, the playoff series and the standings as CSV."""
import csv
import io
from pathlib import Path

import pytest

from app import bracket, forfeits
from conftest import sign_in

STAFF = 218890328273321984
TEAMS = [{"id": 101, "name": "Team 1", "tag": "T1", "seed": 1},
         {"id": 102, "name": "=HYPERLINK(1)", "tag": "T2", "seed": 2}]


def _match(mid, rnd, sa, sb, winner, status="final"):
    return {"id": mid, "round": rnd, "station": 3, "map": "dod_anzio", "status": status,
            "team_a_id": 101, "team_b_id": 102, "score_a": sa, "score_b": sb,
            "winner_team_id": winner, "a_name": "Team 1", "a_tag": "T1", "a_seed": 1,
            "b_name": "=HYPERLINK(1)", "b_tag": "T2", "b_seed": 2}


@pytest.fixture
def staff(client, fake_db):
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "s"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    fake_db.add("FROM lan_schedule m", [_match(1, 1, 120, 80, 101),
                                        _match(2, 2, None, None, 102),
                                        _match(3, 3, None, None, None, status="scheduled")])
    fake_db.add("FROM lan_result_audit a JOIN", [{"ref": "2", "action": "noshow"}])
    fake_db.add("SELECT id, name, tag, seed FROM lan_teams", TEAMS)
    fake_db.add("COUNT(*) AS c FROM lan_teams", {"c": 10})
    fake_db.add("COUNT(*) AS n FROM lan_teams", {"n": 10})
    fake_db.add("FROM lan_settings", None)
    sign_in(client, STAFF)
    return fake_db


def _rows(r):
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    return list(csv.reader(io.StringIO(r.text.lstrip("﻿"))))


def test_the_schedule_export_holds_every_match_and_its_result(client, staff):
    rows = _rows(client.get("/admin/export/schedule.csv"))
    head = rows[0]
    by_id = {r[head.index("match_id")]: dict(zip(head, r)) for r in rows[1:]}
    assert set(by_id) == {"1", "2", "3"}
    assert (by_id["1"]["score_a"], by_id["1"]["score_b"], by_id["1"]["winner"]) == ("120", "80", "Team 1")
    assert by_id["2"]["not_played"] == "No-show" and by_id["2"]["score_a"] == ""
    assert by_id["3"]["status"] == "scheduled" and by_id["3"]["winner"] == ""
    assert by_id["1"]["time"]  # the round's slot on the timetable
    # A team name that reads as a formula is defused, as in the registration export.
    assert by_id["1"]["team_b"] == "'=HYPERLINK(1)"


def test_the_standings_export_ranks_the_field(client, staff):
    rows = _rows(client.get("/admin/export/standings.csv"))
    head = rows[0]
    table = [dict(zip(head, r)) for r in rows[1:]]
    assert sorted(t["rank"] for t in table) == ["1", "2"]
    first = next(t for t in table if t["team"] == "Team 1")
    assert first["wins"] == "1" and first["losses"] == "1"
    assert first["points_for"] == "120" and first["points_against"] == "80"


def test_the_playoffs_export_holds_each_series(client, staff, monkeypatch):
    key = bracket.layout_for(10)["matches"][0]["key"]
    monkeypatch.setattr(bracket, "get_bracket", lambda ed=None: [
        {"mkey": key, "bracket": "upper", "stage": "qf", "station": 2, "map": "dod_flash",
         "team_a_id": 101, "team_b_id": 102, "a_name": "Team 1", "a_tag": "T1",
         "b_name": "Team 2", "b_tag": "T2", "score_a": 2, "score_b": 1,
         "winner_team_id": 101, "status": "final"}])
    monkeypatch.setattr(forfeits, "kinds", lambda scope: {})
    rows = _rows(client.get("/admin/export/playoffs.csv"))
    head = rows[0]
    (series,) = [dict(zip(head, r)) for r in rows[1:]]
    assert series["series"] == key and series["label"]
    assert (series["maps_won_a"], series["maps_won_b"], series["winner"]) == ("2", "1", "Team 1")


@pytest.mark.parametrize("what", ["schedule", "playoffs", "standings"])
def test_only_staff_can_download(client, fake_db, what):
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    sign_in(client, 5)
    r = client.get(f"/admin/export/{what}.csv", follow_redirects=False)
    assert r.status_code in (302, 303, 401, 403) and "text/csv" not in r.headers.get("content-type", "")


def test_an_unknown_export_is_a_404(client, staff):
    assert client.get("/admin/export/players.csv").status_code == 404


def test_the_staff_page_links_all_three():
    page = (Path(__file__).resolve().parents[1] / "app" / "templates" / "admin.html").read_text("utf-8")
    for what in ("schedule", "playoffs", "standings"):
        assert f"url_for('admin_export_{what}')" in page
