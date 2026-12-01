"""Registration through the real routes, against the schema migrate.py built.
Discord ids and SteamIDs are made up."""
import re
from pathlib import Path

import pymysql
import pytest

from app import db, registration
from mysql_helpers import (EDITION, OTHER_EDITION, make_player, make_team, one, rows,
                           sign_in)

MIG = Path(__file__).resolve().parents[1] / "migrations"
CAPTAIN, JOINER, LATE = 100000000000000911, 100000000000000912, 100000000000000913
STEAM_A, STEAM_B, STEAM_C = "STEAM_0:1:11111", "STEAM_0:0:22222", "STEAM_0:1:33333"


def post(c, path, **data):
    return c.post(path, data=data, follow_redirects=False)


def register(c, name="Alpha", steam=STEAM_A):
    return post(c, "/register", name=name, tag="ALP", display_name="cap", steam_id=steam,
                accept_rules="1")


def make_invite(c, label="rifle"):
    assert post(c, "/register/invite", label=label).status_code == 303
    return re.findall(r"/invite/([A-Za-z0-9_-]{20,})", c.get("/register").text)[-1]


def accept(c, token, steam=STEAM_B, alias="joiner"):
    return post(c, f"/invite/{token}", display_name=alias, steam_id=steam, accept_rules="1")


# ── the schema itself ────────────────────────────────────────────────────
def test_every_migration_file_is_recorded():
    files = sorted(p.name for p in MIG.glob("*.sql"))
    recorded = [r["filename"] for r in rows("SELECT filename FROM lan_schema_migrations "
                                            "ORDER BY filename")]
    assert files and recorded == files


def test_health_reports_the_newest_migration(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["migration"] == max(p.name for p in MIG.glob("*.sql"))


def test_a_player_cannot_point_at_another_editions_team():
    past = make_team("Past", edition=OTHER_EDITION)
    with pytest.raises(pymysql.err.IntegrityError):
        make_player(past, "stray", STEAM_A, CAPTAIN, edition=EDITION)


def test_one_discord_account_per_edition():
    t = make_team("Alpha")
    make_player(t, "one", STEAM_A, CAPTAIN)
    with pytest.raises(pymysql.err.IntegrityError):
        make_player(t, "two", STEAM_B, CAPTAIN)


# ── the walk ─────────────────────────────────────────────────────────────
def test_a_captain_registers_and_is_the_first_player(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    team = one("SELECT id, edition, approved_at FROM lan_teams WHERE name=%s", "Alpha")
    assert team["edition"] == EDITION and team["approved_at"] is None
    cap = rows("SELECT discord_id, is_captain, steam_id FROM lan_players WHERE team_id=%s",
               team["id"])
    assert cap == [{"discord_id": CAPTAIN, "is_captain": 1, "steam_id": STEAM_A}]


def test_an_invite_seats_exactly_one_player(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)

    sign_in(client, JOINER, "joiner")
    assert accept(client, token).status_code == 303
    sign_in(client, LATE, "late")
    assert accept(client, token, steam=STEAM_C, alias="late").status_code == 410

    inv = one("SELECT id, accepted_by FROM lan_invites")
    assert inv["accepted_by"] == JOINER
    seated = rows("SELECT discord_id FROM lan_players WHERE invite_id=%s", inv["id"])
    assert seated == [{"discord_id": JOINER}]


def test_an_invite_revoked_after_it_was_read_seats_nobody(client, monkeypatch):
    """The page read the invite as live; it was revoked before the insert ran.
    The seat comes from the invite row, so INSERT ... SELECT finds nothing."""
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    stale = registration.invite_by_token(token)
    db.execute("UPDATE lan_invites SET revoked_at=NOW(), revoked_by=%s", (CAPTAIN,))
    monkeypatch.setattr(registration, "invite_by_token", lambda raw: stale)

    sign_in(client, JOINER, "joiner")
    assert accept(client, token).status_code == 410
    assert rows("SELECT id FROM lan_players WHERE discord_id=%s", JOINER) == []


def test_one_invite_row_cannot_seat_two_players():
    sign_team = make_team("Alpha")
    inv = db.execute("INSERT INTO lan_invites (edition, team_id, token_hash, label) "
                     "VALUES (%s,%s,%s,%s)", (EDITION, sign_team, "a" * 64, "rifle"))
    db.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, invite_id) "
               "VALUES (%s,%s,%s,%s,%s)", (EDITION, sign_team, JOINER, "one", inv))
    with pytest.raises(pymysql.err.IntegrityError):
        db.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, "
                   "invite_id) VALUES (%s,%s,%s,%s,%s)", (EDITION, sign_team, LATE, "two", inv))


def test_the_same_steam_id_cannot_join_twice(client):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client)
    sign_in(client, JOINER, "joiner")
    assert accept(client, token, steam=STEAM_A).status_code == 400
    assert rows("SELECT id FROM lan_players WHERE discord_id=%s", JOINER) == []
