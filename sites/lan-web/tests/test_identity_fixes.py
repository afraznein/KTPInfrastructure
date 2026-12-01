"""Staff identity fixes: re-binding a player's Discord account or SteamID, and an
alternate SteamID for one edition, through the real routes against SQLite.
Discord ids and SteamIDs are synthetic."""
import csv
import io
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app import auth, config, identity, match_stats, registration, roster_history
from app.routes import admin_routes, identity_routes, public
from test_team_registration import ADMIN, NEW, OLD, OTHER, SqliteDB, sign_in

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import build_lan_reports as batch  # noqa: E402

MIG = Path(__file__).resolve().parent.parent / "migrations" / "0025_identity_fixes.sql"
PRIMARY, SECOND, ALT, ALT2 = "STEAM_0:1:11111", "STEAM_0:0:22222", "STEAM_0:0:55555", "STEAM_0:1:66666"
ALT_ID64 = str(76561197960265728 + 55555 * 2)
D_ONE, D_TWO, D_NEW = 500000000000000001, 500000000000000002, 500000000000000009


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    from app import db
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    s = replace(config.settings, edition=NEW, admin_discord_ids=frozenset({ADMIN}))
    for mod in (auth, registration, identity, identity_routes, admin_routes, public):
        monkeypatch.setattr(mod, "settings", s)
    return s


def _team(sdb, edition, name):
    return sdb.conn.execute("INSERT INTO lan_teams (edition, name) VALUES (?, ?)",
                            (edition, name)).lastrowid


def _player(sdb, edition, team, name, steam, discord):
    return sdb.conn.execute(
        "INSERT INTO lan_players (edition, team_id, display_name, steam_id, discord_id, "
        "discord_name, paid_at, paid_by) VALUES (?,?,?,?,?,?,?,?)",
        (edition, team, name, steam, discord, name + "-discord", "2027-01-01 00:00:00", ADMIN)
    ).lastrowid


@pytest.fixture
def field(sdb, cfg):
    blue = _team(sdb, NEW, "=Blue=")
    red = _team(sdb, NEW, "Red")
    past = _team(sdb, OLD, "Blue")
    return {
        "one": _player(sdb, NEW, blue, "one", PRIMARY, D_ONE),
        "two": _player(sdb, NEW, red, "two", SECOND, D_TWO),
        "past": _player(sdb, OLD, past, "past", ALT2, D_ONE),
        "blue": blue,
    }


@pytest.fixture
def staff(client, field):
    sign_in(client, ADMIN, "nein")
    return client


def post(c, path, **data):
    return c.post(path, data={k: str(v) for k, v in data.items()}, follow_redirects=False)


def audit(sdb):
    return [tuple(r) for r in sdb.conn.execute(
        "SELECT actor, action, target, old_value, new_value FROM lan_admin_audit ORDER BY id")]


def row(sdb, pid):
    return sdb.one("SELECT * FROM lan_players WHERE id=?", pid)


def add_alias(c, pid, steam=ALT, reason="region-locked account"):
    return post(c, "/admin/identity/alias/add", player_id=pid, steam_id=steam, reason=reason)


# ── who may use it ───────────────────────────────────────────────────────
GETS = ["/admin/identity", "/admin/identity/player/1", "/admin/identity/aliases.csv",
        "/admin/identity/aliases.json"]
POSTS = [("/admin/identity/rebind", {"player_id": 1, "field": "steam", "value": ALT, "reason": "x"}),
         ("/admin/identity/alias/add", {"player_id": 1, "steam_id": ALT, "reason": "x"}),
         ("/admin/identity/alias/revoke", {"alias_id": 1, "reason": "x"})]


@pytest.mark.parametrize("who", [None, OTHER])
def test_only_staff_reach_any_identity_route(client, sdb, field, who):
    client.cookies.clear()
    if who:
        sign_in(client, who)
    for path in GETS:
        assert client.get(path).status_code == 403, path
    for path, data in POSTS:
        assert post(client, path, **data).status_code == 403, path
    assert row(sdb, field["one"])["steam_id"] == PRIMARY
    assert sdb.count("lan_player_aliases") == 0
    assert audit(sdb) == []


def test_the_pages_render_for_staff(staff, field):
    assert add_alias(staff, field["one"]).status_code == 303
    home = staff.get("/admin/identity")
    assert home.status_code == 200 and ALT in home.text and "one" in home.text
    page = staff.get(f"/admin/identity/player/{field['one']}")
    assert page.status_code == 200 and "region-locked account" in page.text
    assert "player_alias_add" in page.text


# ── re-binding ───────────────────────────────────────────────────────────
def test_a_steam_rebind_keeps_team_and_paid_and_is_logged_with_its_reason(staff, sdb, field):
    before = row(sdb, field["one"])
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="steam",
             value="STEAM_1:0:77777", reason="typed the wrong id")
    assert r.status_code == 303
    after = row(sdb, field["one"])
    assert after["steam_id"] == "STEAM_0:0:77777"
    assert (after["team_id"], after["paid_at"], after["discord_id"]) == \
        (before["team_id"], before["paid_at"], before["discord_id"])
    assert audit(sdb) == [(ADMIN, "player_rebind_steam", f"player:{field['one']}",
                           f"{PRIMARY} | reason: typed the wrong id",
                           "STEAM_0:0:77777 | reason: typed the wrong id")]


def test_a_steam_rebind_onto_another_players_steamid_is_refused(staff, sdb, field):
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="steam",
             value=SECOND, reason="x")
    assert r.status_code == 409 and "two" in r.text
    assert row(sdb, field["one"])["steam_id"] == PRIMARY
    assert audit(sdb) == []


def test_the_collision_check_reads_every_spelling_of_the_account(staff, sdb, field):
    sdb.conn.execute("UPDATE lan_players SET steam_id='0:0:22222' WHERE id=?", (field["two"],))
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="steam",
             value="STEAM_1:0:22222", reason="x")
    assert r.status_code == 409
    assert audit(sdb) == []


def test_a_steam_rebind_onto_another_players_live_alternate_is_refused(staff, sdb, field):
    assert add_alias(staff, field["two"]).status_code == 303
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="steam",
             value=ALT, reason="x")
    assert r.status_code == 409 and "alternate" in r.text
    assert row(sdb, field["one"])["steam_id"] == PRIMARY


def test_a_past_editions_player_does_not_block_a_rebind(staff, sdb, field):
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="steam",
             value=ALT2, reason="their real account")
    assert r.status_code == 303
    assert row(sdb, field["one"])["steam_id"] == ALT2


@pytest.mark.parametrize("value,reason", [("not-a-steamid", "x"), (ALT, " "), (PRIMARY, "x")])
def test_a_bad_or_unchanged_rebind_writes_nothing(staff, sdb, field, value, reason):
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="steam",
             value=value, reason=reason)
    assert r.status_code == 409
    assert row(sdb, field["one"])["steam_id"] == PRIMARY
    assert audit(sdb) == []


def test_a_discord_rebind_clears_the_old_accounts_name_and_is_logged(staff, sdb, field):
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="discord",
             value=D_NEW, reason="locked out of old account")
    assert r.status_code == 303
    after = row(sdb, field["one"])
    assert (after["discord_id"], after["discord_name"], after["steam_id"]) == (D_NEW, None, PRIMARY)
    assert audit(sdb)[0][1:] == ("player_rebind_discord", f"player:{field['one']}",
                                 f"{D_ONE} | reason: locked out of old account",
                                 f"{D_NEW} | reason: locked out of old account")


def test_a_discord_rebind_onto_another_player_in_the_edition_is_refused(staff, sdb, field):
    r = post(staff, "/admin/identity/rebind", player_id=field["one"], field="discord",
             value=D_TWO, reason="x")
    assert r.status_code == 409
    assert row(sdb, field["one"])["discord_id"] == D_ONE
    assert audit(sdb) == []


def test_a_rebind_of_another_editions_player_is_a_404(staff, sdb, field):
    r = post(staff, "/admin/identity/rebind", player_id=field["past"], field="steam",
             value=ALT, reason="x")
    assert r.status_code == 404
    assert row(sdb, field["past"])["steam_id"] == ALT2
    assert staff.get(f"/admin/identity/player/{field['past']}").status_code == 404


# ── alternates ───────────────────────────────────────────────────────────
def test_adding_an_alternate_records_who_why_and_when(staff, sdb, field):
    assert add_alias(staff, field["one"]).status_code == 303
    a = sdb.one("SELECT * FROM lan_player_aliases")
    assert (a["edition"], a["player_id"], a["steam_id"], a["reason"], a["created_by"],
            a["created_by_name"]) == (NEW, field["one"], ALT, "region-locked account", ADMIN, "nein")
    assert audit(sdb) == [(ADMIN, "player_alias_add", f"player:{field['one']}", None,
                           f"{ALT} | reason: region-locked account")]
    assert row(sdb, field["one"])["steam_id"] == PRIMARY


@pytest.mark.parametrize("steam", [SECOND, PRIMARY, "STEAM_1:1:11111"])
def test_an_alternate_that_is_someones_registered_steamid_is_refused(staff, sdb, field, steam):
    assert add_alias(staff, field["one"], steam).status_code == 409
    assert sdb.count("lan_player_aliases") == 0
    assert audit(sdb) == []


def test_one_steamid_cannot_be_a_live_alternate_for_two_players(staff, sdb, field):
    assert add_alias(staff, field["one"]).status_code == 303
    assert add_alias(staff, field["two"]).status_code == 409
    assert sdb.count("lan_player_aliases") == 1


def test_the_database_refuses_a_second_live_alternate_too(sdb, field):
    sql = ("INSERT INTO lan_player_aliases (edition, player_id, steam_id, reason, created_by) "
           "VALUES (?,?,?,?,?)")
    sdb.conn.execute(sql, (NEW, field["one"], ALT, "x", ADMIN))
    with pytest.raises(Exception):
        sdb.conn.execute(sql, (NEW, field["two"], ALT, "x", ADMIN))


def test_an_alternate_needs_a_reason_and_a_valid_steamid(staff, sdb, field):
    assert add_alias(staff, field["one"], reason="").status_code == 409
    assert add_alias(staff, field["one"], steam="nope").status_code == 409
    assert sdb.count("lan_player_aliases") == 0


def test_revoking_keeps_the_row_stops_it_resolving_and_frees_the_steamid(staff, sdb, field):
    add_alias(staff, field["one"])
    aid = sdb.one("SELECT id FROM lan_player_aliases")["id"]
    r = post(staff, "/admin/identity/alias/revoke", alias_id=aid, player_id=field["one"],
             reason="player got their account back")
    assert r.status_code == 303
    a = sdb.one("SELECT * FROM lan_player_aliases WHERE id=?", aid)
    assert a["revoked_at"] and a["revoked_by"] == ADMIN
    assert identity.steam_key(ALT) not in identity.steam_map(NEW)
    assert audit(sdb)[-1][1:] == ("player_alias_revoke", f"player:{field['one']}", ALT,
                                  "revoked | reason: player got their account back")
    assert post(staff, "/admin/identity/alias/revoke", alias_id=aid,
                reason="again").status_code == 303
    assert len(audit(sdb)) == 2
    assert add_alias(staff, field["two"]).status_code == 303


# ── every consumer resolves through one helper ───────────────────────────
def test_the_matcher_credits_an_alternate_to_the_registered_player(staff, sdb, field):
    add_alias(staff, field["one"])
    hit = identity.steam_map(NEW)[identity.steam_key("STEAM_1:0:55555")]
    assert (hit["player_id"], hit["name"], hit["steam_id"], hit["alias"]) == \
        (field["one"], "one", PRIMARY, ALT)
    assert identity.steam_map(NEW)[identity.steam_key(ALT_ID64)]["player_id"] == field["one"]
    assert identity.steam_map(NEW)[identity.steam_key(PRIMARY)]["alias"] is None


def test_the_report_roster_includes_the_alternate(staff, sdb, field):
    add_alias(staff, field["one"])
    roster = batch.roster(NEW)
    assert roster["0:55555"] == {"name": "one", "team": "=Blue="}
    assert roster["1:11111"] == {"name": "one", "team": "=Blue="}
    assert "1:66666" not in roster


def test_the_scoreboard_folds_an_alternate_half_into_the_registered_player(
        staff, sdb, field, monkeypatch):
    add_alias(staff, field["one"])
    base = {"player_name": "one", "team": "=Blue=", "kills": 10, "deaths": 5, "headshots": 1,
            "damage": 100, "flags": 0, "assists": 0, "best_streak": 2}
    monkeypatch.setattr(match_stats, "rows", lambda key: [
        dict(base, half=2, steam_id=ALT), dict(base, half=1, steam_id=PRIMARY),
        dict(base, half=1, steam_id="STEAM_0:0:99999", player_name="stranger")])
    board = match_stats.scoreboard({"match_key": "k", "edition": NEW,
                                    "team_a": "=Blue=", "team_b": "Red"})
    mine = [p for p in board if p["who"] == "one"]
    assert len(mine) == 1 and mine[0]["steam_id"] == PRIMARY
    assert mine[0]["total"]["kills"] == 20 and [h["half"] for h in mine[0]["halves"]] == [1, 2]
    assert any(p["who"] == "stranger" for p in board)


def test_registration_treats_a_live_alternate_as_taken(staff, sdb, field):
    add_alias(staff, field["one"])
    assert registration.steam_taken(ALT)
    assert not registration.steam_taken("STEAM_0:0:88888")


def test_roster_history_does_not_credit_an_alternates_owner_with_the_team(staff, sdb, field):
    add_alias(staff, field["one"])
    later = roster_history.lan_history([ALT_ID64], "denver-2028")
    assert later[ALT_ID64] == []


# ── edition isolation ────────────────────────────────────────────────────
def test_an_alternate_belongs_to_one_edition_only(staff, sdb, field, cfg, monkeypatch):
    add_alias(staff, field["one"])
    assert identity.steam_key(ALT) not in identity.steam_map(OLD)
    assert identity.export_rows(OLD) == []
    aid = sdb.one("SELECT id FROM lan_player_aliases")["id"]
    monkeypatch.setattr(identity, "settings", replace(cfg, edition=OLD))
    monkeypatch.setattr(identity_routes, "settings", replace(cfg, edition=OLD))
    assert post(staff, "/admin/identity/alias/revoke", alias_id=aid,
                reason="x").status_code == 404
    assert sdb.one("SELECT revoked_at FROM lan_player_aliases")["revoked_at"] is None


def test_an_alternate_can_not_be_added_to_another_editions_player(staff, sdb, field):
    assert add_alias(staff, field["past"]).status_code == 404
    assert sdb.count("lan_player_aliases") == 0


def test_the_migration_scopes_the_alias_to_its_players_edition():
    sql = MIG.read_text(encoding="utf-8")
    assert "FOREIGN KEY (player_id, edition)" in sql
    assert "REFERENCES lan_players (id, edition)" in sql
    assert "UNIQUE KEY uq_lan_player_aliases_active (edition, active_steam_id)" in sql


# ── export for anticheat review ──────────────────────────────────────────
def test_the_csv_export_carries_every_alternate_revoked_ones_included(staff, sdb, field):
    add_alias(staff, field["one"])
    add_alias(staff, field["two"], steam="STEAM_0:1:44444", reason="lent account")
    aid = sdb.one("SELECT id FROM lan_player_aliases WHERE player_id=?", field["two"])["id"]
    post(staff, "/admin/identity/alias/revoke", alias_id=aid, reason="done")
    r = staff.get("/admin/identity/aliases.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [x["alternate_steam_id"] for x in rows] == [ALT, "STEAM_0:1:44444"]
    first = rows[0]
    assert (first["player"], first["team"], first["primary_steam_id"],
            first["alternate_steam_id64"], first["reason"], first["added_by"]) == \
        ("one", "'=Blue=", PRIMARY, ALT_ID64, "region-locked account", str(ADMIN))
    assert first["revoked_at"] == "" and rows[1]["revoked_at"] and rows[1]["revoke_reason"] == "done"


def test_the_json_export_names_the_edition(staff, sdb, field):
    add_alias(staff, field["one"])
    body = json.loads(staff.get("/admin/identity/aliases.json").text)
    assert body["edition"] == NEW
    assert [(a["player_id"], a["alternate_steam_id"], a["team"]) for a in body["aliases"]] == \
        [(field["one"], ALT, "=Blue=")]
