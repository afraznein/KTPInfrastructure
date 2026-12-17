"""Team registration end to end, through the real routes, against SQLite with the
keys the migrations declare.

Discord ids here are made up. SteamIDs are synthetic: the normaliser cases keep
the shape of keep-the-prac's fixtures (a flipped Y digit, an extra digit in Z)
without carrying anyone's real id."""
import datetime
import re
import sqlite3
from dataclasses import replace
from pathlib import Path

import pymysql
import pytest

from app import auth, config, db, registration
from app.routes import public, registration_routes
from conftest import as_mysql_errors, prove_steam, sign_in as _sign_in

MIG = Path(__file__).resolve().parent.parent / "migrations"
OLD, NEW = "philly-2026", "philly-2027"
ADMIN, CAPTAIN, PLAYER, OTHER = 111111111111111111, 222222222222222222, 333333333333333333, 444444444444444444
STEAM_A, STEAM_B, STEAM_C = "STEAM_0:1:11111", "STEAM_0:0:22222", "STEAM_0:1:33333"

SCHEMA = """
CREATE TABLE lan_teams (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, name TEXT NOT NULL, tag TEXT,
  seed INTEGER, checked_in_at TEXT, registered_by INTEGER, registered_at TEXT,
  approved_at TEXT, approved_by INTEGER, created_at TEXT,
  pending_name TEXT, pending_tag TEXT, pending_name_at TEXT,
  UNIQUE (edition, name), UNIQUE (id, edition));
CREATE TABLE lan_invites (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, team_id INTEGER NOT NULL,
  token_hash TEXT NOT NULL UNIQUE, label TEXT NOT NULL, steam_hint TEXT,
  is_sub INTEGER NOT NULL DEFAULT 0, created_by INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  sent_at TEXT, send_count INTEGER NOT NULL DEFAULT 1, accepted_at TEXT, accepted_by INTEGER,
  revoked_at TEXT, revoked_by INTEGER,
  FOREIGN KEY (team_id, edition) REFERENCES lan_teams (id, edition) ON DELETE CASCADE);
CREATE TABLE lan_players (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, team_id INTEGER NOT NULL,
  discord_id INTEGER, discord_name TEXT, steam_id TEXT, steam_verified_at TEXT,
  display_name TEXT NOT NULL,
  is_captain INTEGER NOT NULL DEFAULT 0, is_sub INTEGER NOT NULL DEFAULT 0, invite_id INTEGER UNIQUE,
  checked_in_at TEXT, paid_at TEXT, paid_by INTEGER, accepted_rules_at TEXT, UNIQUE (edition, discord_id),
  FOREIGN KEY (team_id, edition) REFERENCES lan_teams (id, edition) ON DELETE CASCADE);
CREATE TABLE lan_admin_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, actor, actor_name, action, target, old_value, new_value,
  at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE UNIQUE INDEX uq_lan_players_id_edition ON lan_players (id, edition);
CREATE TABLE lan_settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE lan_editions (
  edition TEXT PRIMARY KEY, name TEXT, starts_on TEXT, ends_on TEXT, venue_name TEXT,
  venue_address TEXT, timezone TEXT, map_pool TEXT, server_count INTEGER, rosters_lock_at TEXT);
CREATE TABLE lan_player_aliases (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT NOT NULL, player_id INTEGER NOT NULL,
  steam_id TEXT NOT NULL, reason TEXT NOT NULL, created_by INTEGER NOT NULL, created_by_name TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, revoked_at TEXT, revoked_by INTEGER, revoke_reason TEXT,
  active_steam_id TEXT GENERATED ALWAYS AS (CASE WHEN revoked_at IS NULL THEN steam_id END) STORED,
  UNIQUE (edition, active_steam_id),
  FOREIGN KEY (player_id, edition) REFERENCES lan_players (id, edition) ON DELETE CASCADE);
"""


class SqliteDB:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("NOW", 0, lambda: "2027-01-01 00:00:00")
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    def _run(self, sql, params):
        return as_mysql_errors(self.conn.execute, sql.replace("%s", "?").replace(" FOR UPDATE", ""),
                               tuple(params or ()))

    def query_one(self, sql, params=None):
        row = self._run(sql, params).fetchone()
        return dict(row) if row else None

    def query_all(self, sql, params=None):
        return [dict(r) for r in self._run(sql, params).fetchall()]

    def execute(self, sql, params=None):
        return self._run(sql, params).lastrowid

    def execute_all(self, statements):
        first = None
        self.conn.execute("BEGIN")
        try:
            for sql, params in statements:
                n = self._run(sql, params).lastrowid
                first = n if first is None else first
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")
        return first

    def one(self, sql, *params):
        return self.query_one(sql, params)

    def count(self, table, **where):
        cond = " AND ".join(f"{k}=?" for k in where) or "1=1"
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {cond}",
                                 tuple(where.values())).fetchone()[0]


@pytest.fixture
def sdb(monkeypatch):
    s = SqliteDB()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    return s


@pytest.fixture
def cfg(monkeypatch):
    """Point every module that reads settings at one replaceable value."""
    state = {}

    def apply(**kw):
        base = dict(edition=NEW, registration_enabled=True, registration_closes="",
                    roster_max=10, team_cap=None, entry_fee="",
                    admin_discord_ids=frozenset({ADMIN}))
        state["s"] = replace(config.settings, **{**base, **kw})
        for mod in (auth, registration, registration_routes, public):
            monkeypatch.setattr(mod, "settings", state["s"])
    apply()
    return apply


def sign_in(client, discord_id, name="nein"):
    # The app re-issues the session cookie on every response, so a second
    # cookie set beside it would be shadowed; switch users from a clean jar.
    client.cookies.clear()
    _sign_in(client, discord_id, name)


def post(c, path, **data):
    return c.post(path, data=data, follow_redirects=False)


def register(c, name="Alpha", steam=STEAM_A, **extra):
    """steam is the account the captain proved through Steam; None skips the sign-in."""
    extra.setdefault("accept_rules", "1")
    if steam is not None:
        prove_steam(c, steam)
    return post(c, "/register", name=name, tag="ALP", display_name="cap", **extra)


def make_invite(c, label="rifle", **extra):
    r = post(c, "/register/invite", label=label, **extra)
    assert r.status_code == 303, r.text
    page = c.get("/register").text
    return re.findall(r"/invite/([A-Za-z0-9_-]{20,})", page)[-1]


def accept(c, token, steam=STEAM_B, alias="joiner", **extra):
    extra.setdefault("accept_rules", "1")
    if steam is not None:
        prove_steam(c, steam)
    return post(c, f"/invite/{token}", display_name=alias, **extra)


@pytest.fixture
def team_with_invite(client, sdb, cfg):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    return make_invite(client)


# ── the SteamID rule, ported from keep-the-prac ──────────────────────────
def test_a_legacy_id_is_canonicalised_and_an_id64_derived():
    r = registration.normalize_steam_id("STEAM_0:1:11111")
    assert r.ok and r.legacy == "STEAM_0:1:11111"
    assert r.steam_id64 == str(registration.STEAM_ID64_BASE + 11111 * 2 + 1)


def test_an_id64_is_accepted_and_its_legacy_spelling_derived():
    id64 = str(registration.STEAM_ID64_BASE + 44444 * 2)
    r = registration.normalize_steam_id(f"  {id64}\n")
    assert r.ok and r.steam_id64 == id64 and r.legacy == "STEAM_0:0:44444"


def test_the_universe_digit_is_cosmetic():
    zero = registration.normalize_steam_id("STEAM_0:1:11111")
    one = registration.normalize_steam_id("STEAM_1:1:11111")
    assert zero.steam_id64 == one.steam_id64 and one.legacy == "STEAM_0:1:11111"


def test_the_y_digit_names_a_different_account():
    a = registration.normalize_steam_id("STEAM_0:0:4492")
    b = registration.normalize_steam_id("STEAM_0:1:4492")
    assert a.ok and b.ok and a.steam_id64 != b.steam_id64


def test_an_extra_digit_is_a_different_account_not_a_spelling():
    a = registration.normalize_steam_id("STEAM_0:1:443810")
    b = registration.normalize_steam_id("STEAM_0:1:4438710")
    assert a.ok and b.ok and a.steam_id64 != b.steam_id64


@pytest.mark.parametrize("raw,reason", [
    ("", "empty"), ("   ", "empty"), (None, "empty"),
    ("someplayer", "unrecognised"), ("STEAM_0:2:4492", "unrecognised"),
    ("12345678901234567", "unrecognised"),          # 17 digits, outside the individual range
    ("STEAM_0:0:999999999999", "unrecognised"),     # Z so large the id64 leaves the range
    ("STEAM_0:1:１２３", "unrecognised"),             # full-width digits are not digits here
    ("0:1:11111", "unrecognised"),
])
def test_bad_input_is_refused_with_a_reason_and_never_throws(raw, reason):
    r = registration.normalize_steam_id(raw)
    assert (r.ok, r.reason) == (False, reason)


# ── auth ─────────────────────────────────────────────────────────────────
def test_the_captain_page_sends_a_stranger_to_sign_in(client, sdb, cfg):
    r = client.get("/register", follow_redirects=False)
    assert r.status_code == 303 and "/login?next=/register" in r.headers["location"]


@pytest.mark.parametrize("path", ["/register", "/register/invite", "/register/team",
                                  "/invite/whatever"])
def test_every_write_needs_a_signed_in_user(client, sdb, cfg, path):
    assert post(client, path, name="x", label="x").status_code == 401
    assert sdb.count("lan_teams") == 0 and sdb.count("lan_invites") == 0


def test_a_player_who_is_not_captain_cannot_change_the_registration(client, sdb, cfg, team_with_invite):
    sign_in(client, PLAYER, "joiner")
    assert accept(client, team_with_invite).status_code == 303
    assert post(client, "/register/invite", label="x").status_code == 403
    assert post(client, "/register/team", name="Renamed").status_code == 403


@pytest.mark.parametrize("path", ["/admin/registration", "/admin/registration.csv"])
def test_staff_pages_refuse_a_signed_in_non_admin(client, sdb, cfg, path):
    sign_in(client, CAPTAIN)
    assert client.get(path).status_code == 403


# ── registering ──────────────────────────────────────────────────────────
def test_a_captain_registers_a_team_and_is_its_first_player(client, sdb, cfg):
    sign_in(client, CAPTAIN, "cap")
    assert register(client, steam="STEAM_1:1:11111").status_code == 303
    t = sdb.one("SELECT * FROM lan_teams")
    assert (t["edition"], t["name"], t["tag"], t["registered_by"]) == (NEW, "Alpha", "ALP", CAPTAIN)
    assert t["approved_at"] is None
    p = sdb.one("SELECT * FROM lan_players")
    assert (p["team_id"], p["discord_id"], p["is_captain"], p["edition"]) == (t["id"], CAPTAIN, 1, NEW)
    assert p["steam_id"] == "STEAM_0:1:11111"         # stored in one spelling
    page = client.get("/register").text
    assert "Alpha" in page and "awaiting approval" in page


def test_the_register_page_is_named_for_what_the_visitor_can_do(client, sdb, cfg):
    sign_in(client, CAPTAIN, "cap")
    assert "<title>Register a team · " in client.get("/register").text
    assert register(client).status_code == 303
    assert "<title>My team · " in client.get("/register").text


def test_a_typed_steamid_without_a_steam_sign_in_registers_nothing(client, sdb, cfg):
    sign_in(client, CAPTAIN)
    r = register(client, steam=None, steam_id=STEAM_A)
    assert r.status_code == 400 and "Sign in through Steam" in r.text
    assert sdb.count("lan_teams") == 0


def test_a_duplicate_team_name_leaves_no_half_written_team(client, sdb, cfg):
    sign_in(client, CAPTAIN)
    assert register(client).status_code == 303
    sign_in(client, OTHER)
    assert register(client, steam=STEAM_C).status_code == 400
    assert sdb.count("lan_teams") == 1 and sdb.count("lan_players") == 1


def test_a_closed_registration_takes_no_team(client, sdb, cfg):
    cfg(registration_closes="2020-01-01T00:00:00+00:00")
    sign_in(client, CAPTAIN)
    r = register(client)
    assert r.status_code == 400 and "has closed" in r.text
    assert sdb.count("lan_teams") == 0


def test_registration_is_off_until_switched_on(client, sdb, monkeypatch):
    s = replace(config.settings, edition=NEW, registration_enabled=False)
    for mod in (auth, registration, registration_routes, public):
        monkeypatch.setattr(mod, "settings", s)
    sign_in(client, CAPTAIN)
    r = register(client)
    assert r.status_code == 400 and "not open" in r.text
    assert sdb.count("lan_teams") == 0


def test_the_team_cap_refuses_one_more(client, sdb, cfg):
    cfg(team_cap=1)
    sign_in(client, CAPTAIN)
    assert register(client).status_code == 303
    sign_in(client, OTHER)
    assert register(client, name="Bravo", steam=STEAM_C).status_code == 400
    assert sdb.count("lan_teams") == 1


def test_an_unreadable_close_date_counts_as_closed(fake_db):
    s = replace(config.settings, registration_enabled=True, registration_closes="next friday")
    old = registration.settings
    registration.settings = s
    try:
        st = registration.status()
        assert st["open"] is False and st["bad_close"] is True
        registration.settings = replace(s, registration_closes="2027-06-30T23:59:00")
        assert registration.status()["open"] is False      # no offset is ambiguous
    finally:
        registration.settings = old


# ── invites ──────────────────────────────────────────────────────────────
def test_an_invited_player_signs_in_confirms_and_joins(client, sdb, cfg, team_with_invite):
    assert sdb.count("lan_invites") == 1
    inv = sdb.one("SELECT * FROM lan_invites")
    assert team_with_invite not in str(inv.values())   # only the hash is stored
    page = client.get("/register").text
    assert "invited" in page
    client.cookies.clear()
    assert "Sign in to accept" in client.get(f"/invite/{team_with_invite}").text
    sign_in(client, PLAYER, "joiner")
    assert accept(client, team_with_invite, steam="STEAM_1:0:22222").status_code == 303
    p = sdb.one("SELECT * FROM lan_players WHERE discord_id=?", PLAYER)
    assert (p["team_id"], p["is_captain"], p["steam_id"], p["invite_id"], p["edition"]) == \
        (inv["team_id"], 0, STEAM_B, inv["id"], NEW)
    assert sdb.one("SELECT accepted_by FROM lan_invites")["accepted_by"] == PLAYER


def test_an_invite_link_seats_one_player_only(client, sdb, cfg, team_with_invite):
    sign_in(client, PLAYER)
    assert accept(client, team_with_invite).status_code == 303
    sign_in(client, OTHER)
    assert accept(client, team_with_invite, steam=STEAM_C).status_code == 410
    assert "already been accepted" in client.get(f"/invite/{team_with_invite}").text
    assert sdb.count("lan_players") == 2


def test_the_unique_invite_key_holds_even_if_the_state_check_is_skipped(sdb):
    t = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'T')", (NEW,))
    i = sdb.execute("INSERT INTO lan_invites (edition, team_id, token_hash, label) VALUES (?,?, 'h', 'x')",
                    (NEW, t))
    sdb.execute("INSERT INTO lan_players (edition, team_id, display_name, invite_id) VALUES (?,?, 'a', ?)",
                (NEW, t, i))
    with pytest.raises(pymysql.err.IntegrityError, match="invite"):
        sdb.execute("INSERT INTO lan_players (edition, team_id, display_name, invite_id) VALUES (?,?, 'b', ?)",
                    (NEW, t, i))


def test_an_invite_dies_when_registration_closes(client, sdb, cfg, team_with_invite):
    cfg(registration_closes="2020-01-01T00:00:00+00:00")
    sign_in(client, PLAYER)
    assert "stop working when rosters lock" in client.get(f"/invite/{team_with_invite}").text
    assert accept(client, team_with_invite).status_code == 400
    assert sdb.count("lan_players", discord_id=PLAYER) == 0
    cfg(registration_closes=(datetime.datetime.now(datetime.timezone.utc)
                             + datetime.timedelta(days=30)).isoformat())
    assert accept(client, team_with_invite).status_code == 303


def test_a_new_link_kills_the_old_one(client, sdb, cfg, team_with_invite):
    iid = sdb.one("SELECT id FROM lan_invites")["id"]
    r = post(client, "/register/invite/resend", invite_id=str(iid))
    assert r.status_code == 303
    fresh = re.findall(r"/invite/([A-Za-z0-9_-]{20,})", client.get("/register").text)[-1]
    assert fresh != team_with_invite
    sign_in(client, PLAYER)
    assert accept(client, team_with_invite).status_code == 404
    assert accept(client, fresh).status_code == 303


def test_a_new_link_asks_first_and_roster_places_are_not_called_seats(client, sdb, cfg, team_with_invite):
    page = client.get("/register").text
    form = re.search(r'<form method="post" action="[^"]*/register/invite/resend"[^>]*>', page).group(0)
    assert "data-confirm=" in form and "old link stops working" in form
    assert "roster places used" in page and " seats used" not in page
    assert "Pre-fills their form" not in page


def test_a_cancelled_invite_frees_its_seat_and_its_link_dies(client, sdb, cfg, team_with_invite):
    iid = sdb.one("SELECT id FROM lan_invites")["id"]
    assert post(client, "/register/invite/cancel", invite_id=str(iid)).status_code == 303
    assert registration.roster_used(sdb.one("SELECT id FROM lan_teams")["id"]) == 1
    sign_in(client, PLAYER)
    assert accept(client, team_with_invite).status_code == 410


def test_a_player_already_on_a_roster_cannot_take_a_second_seat(client, sdb, cfg, team_with_invite):
    r = accept(client, team_with_invite, steam=STEAM_C)    # the captain, on their own link
    assert r.status_code == 409 and "already on this team" in r.text
    inv = sdb.one("SELECT accepted_at, revoked_at FROM lan_invites")
    assert inv["accepted_at"] is None and inv["revoked_at"]
    assert sdb.count("lan_players") == 1


def test_a_steamid_already_on_a_roster_is_refused(client, sdb, cfg, team_with_invite):
    sign_in(client, PLAYER)
    assert accept(client, team_with_invite, steam=STEAM_A).status_code == 400


# ── roster limit ─────────────────────────────────────────────────────────
def test_the_roster_limit_counts_the_captain_and_waiting_invites(client, sdb, cfg):
    cfg(roster_max=3)
    sign_in(client, CAPTAIN)
    assert register(client).status_code == 303
    make_invite(client, "one")
    make_invite(client, "two", is_sub="1")
    r = post(client, "/register/invite", label="three")
    assert r.status_code == 400 and "roster is full" in r.text
    assert sdb.count("lan_invites") == 2
    assert sdb.count("lan_invites", is_sub=1) == 1


def test_the_default_roster_limit_is_ten():
    assert config.load().roster_max == 10


# ── edition scope ────────────────────────────────────────────────────────
def test_a_link_from_another_edition_does_not_open(client, sdb, cfg):
    t = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Old')", (OLD,))
    sdb.execute("INSERT INTO lan_invites (edition, team_id, token_hash, label) VALUES (?,?,?, 'x')",
                (OLD, t, registration.hash_token("oldtoken")))
    sign_in(client, PLAYER)
    assert client.get("/invite/oldtoken").status_code == 404
    assert accept(client, "oldtoken").status_code == 404
    assert sdb.count("lan_players") == 0


def test_last_editions_captain_can_register_again(client, sdb, cfg):
    t = sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Alpha')", (OLD,))
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain, steam_id) "
                "VALUES (?,?,?, 'cap', 1, ?)", (OLD, t, CAPTAIN, STEAM_A))
    sign_in(client, CAPTAIN)
    assert register(client).status_code == 303
    assert sdb.count("lan_teams", name="Alpha") == 2
    assert sdb.count("lan_players", discord_id=CAPTAIN, edition=NEW) == 1


def test_the_public_list_shows_only_this_editions_approved_teams(client, sdb, cfg):
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'LastYear')", (OLD,))
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'StaffAdded')", (NEW,))
    sign_in(client, CAPTAIN)
    assert register(client, name="Pending").status_code == 303
    client.cookies.clear()
    page = client.get("/teams").text
    assert "StaffAdded" in page
    assert "LastYear" not in page
    assert "Pending" not in page.split('id="waiting-h"', 1)[0]  # only in the waiting section
    # /registration is for signing up; it counts the field and links the list.
    page = client.get("/registration").text
    assert "StaffAdded" not in page and 'href="http://testserver/teams"' in page
    assert "2 teams registered, 1 of them waiting for staff approval." in page
    pid = sdb.one("SELECT id FROM lan_teams WHERE name='Pending'")["id"]
    assert client.get(f"/team/{pid}").status_code == 404


# ── staff ────────────────────────────────────────────────────────────────
def test_staff_approve_and_the_team_goes_public(client, sdb, cfg, team_with_invite):
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    sign_in(client, ADMIN, "staff")
    page = client.get("/admin/registration").text
    assert "Waiting for approval (1)" in page and "rifle" in page and "Invited:" in page
    assert post(client, "/admin/registration/approve", team_id=str(tid), approve="1").status_code == 303
    t = sdb.one("SELECT approved_at, approved_by FROM lan_teams")
    assert t["approved_at"] and t["approved_by"] == ADMIN
    a = sdb.one("SELECT * FROM lan_admin_audit")
    assert (a["action"], a["target"], a["actor"]) == ("team_approve", f"team:{tid}", ADMIN)
    assert "Alpha" in client.get("/teams").text
    # a repeated approve is not a second decision
    post(client, "/admin/registration/approve", team_id=str(tid), approve="1")
    assert sdb.count("lan_admin_audit") == 1


# ── a captain's rename waits for staff ───────────────────────────────────
TEAM_COLS = "SELECT name, tag, approved_at, pending_name, pending_tag FROM lan_teams"


def rename(c, name="Bravo", tag="BRV"):
    return post(c, "/register/team", name=name, tag=tag)


def decide(c, tid, confirm, name="Bravo", tag="BRV"):
    data = dict(team_id=str(tid), pending_name=name, pending_tag=tag)
    if confirm:
        data["confirm"] = "1"
    return post(c, "/admin/registration/rename", **data)


def test_an_approved_teams_rename_is_held_and_it_stays_listed(client, sdb, cfg, team_with_invite):
    sdb.execute("UPDATE lan_teams SET approved_at='x', approved_by=?", (ADMIN,))
    assert rename(client).status_code == 303
    assert sdb.one(TEAM_COLS) == {"name": "Alpha", "tag": "ALP", "approved_at": "x",
                                  "pending_name": "Bravo", "pending_tag": "BRV"}
    public_page = client.get("/teams").text
    assert "Alpha" in public_page and "Bravo" not in public_page
    assert "Waiting for staff" in client.get("/register").text


def test_a_staff_added_teams_rename_is_held_too(client, sdb, cfg):
    tid = sdb.execute("INSERT INTO lan_teams (edition, name, tag) VALUES (?, 'Alpha', 'ALP')", (NEW,))
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain) "
                "VALUES (?, ?, ?, 'cap', 1)", (NEW, tid, CAPTAIN))
    sign_in(client, CAPTAIN, "cap")
    assert rename(client).status_code == 303
    assert sdb.one(TEAM_COLS)["name"] == "Alpha"
    public_page = client.get("/teams").text
    assert "Alpha" in public_page and "Bravo" not in public_page


def test_staff_confirm_a_rename_and_it_is_recorded(client, sdb, cfg, team_with_invite):
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    sdb.execute("UPDATE lan_teams SET approved_at='x', approved_by=?", (ADMIN,))
    rename(client)
    sign_in(client, ADMIN, "staff")
    assert "Rename asked for" in client.get("/admin/registration").text
    assert decide(client, tid, True).status_code == 303
    assert sdb.one(TEAM_COLS) == {"name": "Bravo", "tag": "BRV", "approved_at": "x",
                                  "pending_name": None, "pending_tag": None}
    a = sdb.one("SELECT actor, action, target, old_value, new_value FROM lan_admin_audit")
    assert a == {"actor": ADMIN, "action": "team_rename_confirm", "target": f"team:{tid}",
                 "old_value": "Alpha [ALP]", "new_value": "Bravo [BRV]"}
    assert "Bravo" in client.get("/teams").text
    # a second click finds nothing waiting and records nothing
    decide(client, tid, True)
    assert sdb.count("lan_admin_audit") == 1


def test_staff_reject_a_rename_and_it_is_recorded(client, sdb, cfg, team_with_invite):
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    rename(client, tag="")
    assert sdb.one(TEAM_COLS)["pending_tag"] is None
    sign_in(client, ADMIN, "staff")
    assert decide(client, tid, False, tag="").status_code == 303
    t = sdb.one(TEAM_COLS)
    assert (t["name"], t["tag"], t["pending_name"]) == ("Alpha", "ALP", None)
    a = sdb.one("SELECT action, old_value, new_value FROM lan_admin_audit")
    assert a == {"action": "team_rename_reject", "old_value": "Alpha [ALP]", "new_value": None}


def test_staff_never_confirm_a_name_they_did_not_see(client, sdb, cfg, team_with_invite):
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    rename(client)
    rename(client, name="Charlie", tag="CHA")
    sign_in(client, ADMIN, "staff")
    assert decide(client, tid, True).status_code == 303
    t = sdb.one(TEAM_COLS)
    assert (t["name"], t["pending_name"]) == ("Alpha", "Charlie")
    assert sdb.count("lan_admin_audit") == 0


def test_saving_the_current_name_withdraws_a_waiting_rename(client, sdb, cfg, team_with_invite):
    rename(client)
    assert rename(client, name="Alpha", tag="ALP").status_code == 303
    assert sdb.one(TEAM_COLS)["pending_name"] is None


def test_a_rename_to_a_taken_name_is_refused_up_front(client, sdb, cfg, team_with_invite):
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Bravo')", (NEW,))
    r = rename(client)
    assert r.status_code == 400 and "already registered" in r.text
    assert sdb.one(TEAM_COLS + " WHERE name='Alpha'")["pending_name"] is None


def test_confirming_a_name_taken_since_rolls_back_with_no_record(client, sdb, cfg, team_with_invite):
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    rename(client)
    sdb.execute("INSERT INTO lan_teams (edition, name) VALUES (?, 'Bravo')", (NEW,))
    sign_in(client, ADMIN, "staff")
    assert decide(client, tid, True).status_code == 409
    assert sdb.one(TEAM_COLS + " WHERE id=?", tid)["pending_name"] == "Bravo"
    assert sdb.count("lan_admin_audit") == 0


def test_only_staff_decide_a_rename(client, sdb, cfg, team_with_invite):
    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    rename(client)
    assert decide(client, tid, True).status_code in (401, 403)
    assert sdb.one(TEAM_COLS)["name"] == "Alpha"


def test_staff_remove_a_stale_invite_and_its_link_dies(client, sdb, cfg, team_with_invite):
    iid = sdb.one("SELECT id FROM lan_invites")["id"]
    sign_in(client, ADMIN)
    assert post(client, "/admin/registration/invite/remove", invite_id=str(iid)).status_code == 303
    assert sdb.one("SELECT revoked_by FROM lan_invites")["revoked_by"] == ADMIN
    assert sdb.one("SELECT action FROM lan_admin_audit")["action"] == "invite_remove"
    sign_in(client, PLAYER)
    assert accept(client, team_with_invite).status_code == 410


def test_staff_resend_shows_a_fresh_link_once(client, sdb, cfg, team_with_invite):
    iid = sdb.one("SELECT id FROM lan_invites")["id"]
    sign_in(client, ADMIN)
    assert post(client, "/admin/registration/invite/resend", invite_id=str(iid)).status_code == 303
    page = client.get("/admin/registration").text
    fresh = re.findall(r"/invite/([A-Za-z0-9_-]{20,})", page)[-1]
    assert fresh != team_with_invite
    assert fresh not in client.get("/admin/registration").text   # shown once
    assert sdb.one("SELECT send_count FROM lan_invites")["send_count"] == 2
    assert sdb.one("SELECT action FROM lan_admin_audit")["action"] == "invite_resend"


def test_staff_export_carries_every_seat_and_defuses_formulas(client, sdb, cfg, team_with_invite):
    sdb.execute("UPDATE lan_teams SET name='=HYPERLINK(1)'")
    sign_in(client, ADMIN)
    r = client.get("/admin/registration.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().split("\n")
    assert lines[0].split(",") == registration.EXPORT_HEADER
    assert len(lines) == 3
    assert any(",captain,confirmed,cap," in l and STEAM_A in l for l in lines)
    assert any(",player,invited,rifle," in l for l in lines)
    assert all("'=HYPERLINK(1)" in l for l in lines[1:])


def test_the_migration_declares_the_keys_the_tests_rely_on():
    sql = (MIG / "0021_team_registration.sql").read_text(encoding="utf-8")
    assert "UNIQUE KEY uq_lan_players_invite (invite_id)" in sql
    assert "UNIQUE KEY uq_lan_invites_token (token_hash)" in sql
    assert re.search(r"FOREIGN KEY \(team_id, edition\)\s+REFERENCES lan_teams \(id, edition\)", sql)
    assert b"\r" not in (MIG / "0021_team_registration.sql").read_bytes()
