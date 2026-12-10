"""The entry-fee paid flag, through the real routes, against SQLite. Discord ids
and SteamIDs are synthetic, as in test_team_registration."""
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app import auth, config, db, paid, registration
from app.routes import public, registration_routes
from test_team_registration import (ADMIN, CAPTAIN, NEW, OTHER, PLAYER, STEAM_C, SqliteDB,
                                    accept, make_invite, post, register, sign_in)

MIG = Path(__file__).resolve().parent.parent / "migrations" / "0024_paid_flag.sql"
PAYMENT_WORDS = re.compile(r"amount|price|card|iban|account|routing|payment|method|stripe|paypal|"
                           r"venmo|cvv|cvc|expir|currency", re.I)


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    s = replace(config.settings, edition=NEW, registration_enabled=True, registration_closes="",
                roster_max=10, team_cap=None, entry_fee="$40 per player",
                admin_discord_ids=frozenset({ADMIN}))
    for mod in (auth, registration, registration_routes, public, paid):
        monkeypatch.setattr(mod, "settings", s)
    return s


@pytest.fixture
def roster(client, sdb, cfg):
    """Captain, one accepted invite, one invite still waiting."""
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    token = make_invite(client, label="rifle")
    make_invite(client, label="waiting")
    sign_in(client, PLAYER, "joiner")
    assert accept(client, token).status_code == 303
    cap = sdb.one("SELECT id FROM lan_players WHERE discord_id=?", CAPTAIN)["id"]
    joiner = sdb.one("SELECT id FROM lan_players WHERE discord_id=?", PLAYER)["id"]
    return {"captain": cap, "joiner": joiner, "team": sdb.one("SELECT id FROM lan_teams")["id"]}


def toggle(c, pid, on=True):
    data = {"player_id": str(pid)}
    if on:
        data["paid"] = "1"
    return c.post("/admin/registration/paid", data=data, follow_redirects=False)


def audit(sdb):
    return [tuple(r) for r in sdb.conn.execute(
        "SELECT actor, action, target, old_value, new_value FROM lan_admin_audit ORDER BY id")]


# ── who may flip it ──────────────────────────────────────────────────────
def test_a_stranger_cannot_mark_anyone_paid(client, sdb, cfg, roster):
    client.cookies.clear()
    assert toggle(client, roster["joiner"]).status_code == 403
    assert sdb.one("SELECT COUNT(*) AS n FROM lan_players WHERE paid_at IS NULL")["n"] == 2
    assert audit(sdb) == []


@pytest.mark.parametrize("who", [CAPTAIN, PLAYER, OTHER])
def test_only_staff_can_mark_paid_not_the_captain_nor_the_player(client, sdb, cfg, roster, who):
    sign_in(client, who)
    assert toggle(client, roster["joiner"]).status_code == 403
    assert sdb.one("SELECT paid_at FROM lan_players WHERE id=?", roster["joiner"])["paid_at"] is None
    assert audit(sdb) == []


# ── the flip and its record ──────────────────────────────────────────────
def test_staff_mark_a_player_paid_and_the_decision_is_logged(client, sdb, cfg, roster):
    sign_in(client, ADMIN, "staff")
    r = toggle(client, roster["joiner"])
    assert r.status_code == 303 and f"#player-{roster['joiner']}" in r.headers["location"]
    p = sdb.one("SELECT paid_at, paid_by FROM lan_players WHERE id=?", roster["joiner"])
    assert p["paid_at"] and p["paid_by"] == ADMIN
    assert audit(sdb) == [(ADMIN, "player_paid", f"player:{roster['joiner']}", "unpaid", "paid")]


def test_unmarking_clears_the_flag_and_is_logged_too(client, sdb, cfg, roster):
    sign_in(client, ADMIN, "staff")
    toggle(client, roster["joiner"])
    assert toggle(client, roster["joiner"], on=False).status_code == 303
    p = sdb.one("SELECT paid_at, paid_by FROM lan_players WHERE id=?", roster["joiner"])
    assert p == {"paid_at": None, "paid_by": None}
    assert [a[1] for a in audit(sdb)] == ["player_paid", "player_unpaid"]


def test_a_repeated_click_is_not_a_second_decision(client, sdb, cfg, roster):
    sign_in(client, ADMIN)
    toggle(client, roster["joiner"])
    toggle(client, roster["joiner"])
    assert len(audit(sdb)) == 1


def test_the_guarded_write_logs_nothing_when_the_state_already_moved(client, sdb, cfg, roster):
    """Two staff racing: the second lands after the first committed."""
    sign_in(client, ADMIN)
    sdb.execute("UPDATE lan_players SET paid_at='x', paid_by=? WHERE id=?", (ADMIN, roster["joiner"]))

    class Req:
        session = {auth.SESSION_ID: ADMIN, auth.SESSION_NAME: "staff"}
    paid.set_paid(Req(), ADMIN, roster["joiner"], True)
    assert audit(sdb) == []


def _old_edition_player(sdb):
    tid = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES ('philly-2026', 'LastYear')")
    return sdb.execute(
        "INSERT INTO lan_players (edition, team_id, discord_id, display_name, paid_at) "
        "VALUES ('philly-2026', ?, ?, 'veteran', 'x')", (tid, OTHER))


def test_a_player_from_another_edition_is_refused(client, sdb, cfg, roster):
    old = _old_edition_player(sdb)
    sign_in(client, ADMIN)
    assert toggle(client, old, on=False).status_code == 400
    assert toggle(client, "nope").status_code == 400
    assert audit(sdb) == []


# ── confirmed ────────────────────────────────────────────────────────────
def test_an_unconfirmed_player_has_no_toggle_and_cannot_be_marked(client, sdb, cfg, roster):
    # Not reachable through the accept flow; a row tied to an invite never accepted.
    tid = roster["team"]
    iid = sdb.one("SELECT id FROM lan_invites WHERE label='waiting'")["id"]
    ghost = sdb.execute(
        "INSERT INTO lan_players (edition, team_id, discord_id, steam_id, display_name, invite_id) "
        "VALUES (?, ?, ?, ?, 'ghost', ?)", (NEW, tid, OTHER, STEAM_C, iid))
    sign_in(client, ADMIN)
    page = client.get("/admin/registration").text
    row = re.search(rf'<tr id="player-{ghost}">.*?</tr>', page, re.S).group(0)
    assert "admin/registration/paid" not in row
    assert re.search(rf'<tr id="player-{roster["joiner"]}">.*?admin/registration/paid.*?</tr>',
                     page, re.S)
    assert toggle(client, ghost).status_code == 400
    assert audit(sdb) == []


def test_a_waiting_invite_has_no_toggle(client, sdb, cfg, roster):
    sign_in(client, ADMIN)
    page = client.get("/admin/registration").text
    assert page.count('admin/registration/paid"') == 2    # captain and joiner only


def test_directly_placed_players_count_as_confirmed(client, sdb, cfg, roster):
    """A staff-added player or a placed free agent has a roster row and no invite."""
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, steam_id, display_name) "
                "VALUES (?, ?, ?, ?, 'placed')", (NEW, roster["team"], OTHER, STEAM_C))
    placed = sdb.one("SELECT id FROM lan_players WHERE display_name='placed'")["id"]
    assert paid.player(placed)["confirmed"] == 1
    sign_in(client, ADMIN)
    assert toggle(client, placed).status_code == 303


# ── totals ───────────────────────────────────────────────────────────────
def test_totals_per_team_and_overall(client, sdb, cfg, roster):
    sign_in(client, OTHER, "cap2")
    assert register(client, name="Bravo", steam=STEAM_C).status_code == 303
    sign_in(client, ADMIN)
    toggle(client, roster["joiner"])
    teams = registration.admin_teams()
    overall = paid.annotate(teams)
    assert overall == {"confirmed": 3, "paid": 1, "unpaid": 2}
    by_name = {t["name"]: t["fee"] for t in teams}
    assert by_name == {"Alpha": {"confirmed": 2, "paid": 1, "unpaid": 1},
                       "Bravo": {"confirmed": 1, "paid": 0, "unpaid": 1}}
    page = client.get("/admin/registration").text
    assert "Entry fee $40 per player: <strong>1</strong> paid, <strong>2</strong> not paid." in page


def test_another_editions_players_stay_out_of_the_totals(client, sdb, cfg, roster):
    _old_edition_player(sdb)
    assert paid.annotate(registration.admin_teams()) == {"confirmed": 2, "paid": 0, "unpaid": 2}


# ── no payment details ───────────────────────────────────────────────────
def test_the_migration_adds_a_flag_and_its_author_only():
    sql = MIG.read_text(encoding="utf-8")
    body = "\n".join(l for l in sql.splitlines() if not l.lstrip().startswith("--"))
    assert set(re.findall(r"ADD COLUMN (\w+)", body)) == {"paid_at", "paid_by"}
    assert "CREATE TABLE" not in body.upper()


def test_no_payment_field_exists_anywhere_in_the_schema():
    cols = []
    for f in sorted(MIG.parent.glob("*.sql")):
        body = "\n".join(l for l in f.read_text(encoding="utf-8").splitlines()
                         if not l.lstrip().startswith("--"))
        cols += re.findall(r"^\s+`?(\w+)`?\s+(?:INT|BIGINT|VARCHAR|CHAR|TEXT|TIMESTAMP|DATETIME|"
                           r"TINYINT|DECIMAL|SMALLINT|JSON|MEDIUMTEXT|ENUM|DATE|BOOLEAN)",
                           body, re.M | re.I)
        cols += re.findall(r"ADD COLUMN `?(\w+)", body, re.I)
    assert "paid_at" in cols and "token_hash" in cols      # the parser sees real columns
    assert [c for c in cols if PAYMENT_WORDS.search(c)] == []


def test_the_toggle_takes_no_payment_input(client, sdb, cfg, roster):
    sign_in(client, ADMIN)
    page = client.get("/admin/registration").text
    forms = re.findall(r'<form[^>]*admin/registration/paid.*?</form>', page, re.S)
    names = {n for f in forms for n in re.findall(r'name="(\w+)"', f)}
    assert names == {"player_id", "paid"}


# ── export ───────────────────────────────────────────────────────────────
def _export_rows(client):
    import csv
    import io
    r = client.get("/admin/registration.csv")
    assert r.status_code == 200
    return list(csv.DictReader(io.StringIO(r.text)))


def test_the_export_carries_paid_and_when(client, sdb, cfg, roster):
    sign_in(client, ADMIN)
    toggle(client, roster["joiner"])
    stamp = sdb.one("SELECT paid_at FROM lan_players WHERE id=?", roster["joiner"])["paid_at"]
    rows = {r["alias"]: r for r in _export_rows(client)}
    assert rows["joiner"]["paid"] == "yes" and rows["joiner"]["paid_at"] == str(stamp)
    assert rows["cap"]["paid"] == "no" and rows["cap"]["paid_at"] == ""
    assert rows["waiting"]["status"] == "invited"
    assert rows["waiting"]["paid"] == "" and rows["waiting"]["paid_at"] == ""


def test_an_unconfirmed_row_exports_no_paid_state(client, sdb, cfg, roster):
    iid = sdb.one("SELECT id FROM lan_invites WHERE label='waiting'")["id"]
    sdb.execute(
        "INSERT INTO lan_players (edition, team_id, discord_id, steam_id, display_name, invite_id, "
        "paid_at) VALUES (?, ?, ?, ?, 'ghost', ?, 'x')", (NEW, roster["team"], OTHER, STEAM_C, iid))
    sign_in(client, ADMIN)
    assert {r["alias"]: r["paid"] for r in _export_rows(client)}["ghost"] == ""


def test_the_export_adds_no_payment_column(client, sdb, cfg, roster):
    sign_in(client, ADMIN)
    header = client.get("/admin/registration.csv").text.split("\n")[0].split(",")
    assert header[-2:] == ["paid", "paid_at"]
    assert [c for c in header if PAYMENT_WORDS.search(c)] == []


def test_the_export_says_everything_staff_know_about_each_player(client, sdb, cfg, roster):
    sdb.execute("UPDATE lan_teams SET approved_at='2027-05-02 10:00:00', approved_by=?", (ADMIN,))
    sdb.execute("UPDATE lan_players SET accepted_rules_at='2027-05-01 09:00:00', "
                "checked_in_at='2027-06-11 13:00:00', steam_verified_at='2027-05-01 09:05:00' "
                "WHERE id=?", (roster["joiner"],))
    sign_in(client, ADMIN)
    toggle(client, roster["joiner"])
    team = sdb.one("SELECT registered_at FROM lan_teams")
    rows = {r["alias"]: r for r in _export_rows(client)}
    j = rows["joiner"]
    assert (j["rules_accepted_at"], j["checked_in_at"], j["steam_verified_at"]) == (
        "2027-05-01 09:00:00", "2027-06-11 13:00:00", "2027-05-01 09:05:00")
    assert j["paid_marked_by"] == str(ADMIN)
    assert (j["team_registered_at"], j["team_approved_at"], j["team_approved_by"]) == (
        str(team["registered_at"]), "2027-05-02 10:00:00", str(ADMIN))
    cap = rows["cap"]
    assert cap["checked_in_at"] == "" and cap["rules_accepted_at"] != "" and cap["paid_marked_by"] == ""
    # A waiting invite has no player row, so nothing per-player, but its team's times.
    w = rows["waiting"]
    assert w["checked_in_at"] == w["rules_accepted_at"] == w["paid_marked_by"] == ""
    assert w["team_approved_by"] == str(ADMIN)
