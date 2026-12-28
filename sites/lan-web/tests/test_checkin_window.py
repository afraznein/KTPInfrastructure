"""Check-in is closed until staff open it, a first check-in stands, the player
is shown when they checked in, and the board's status column reaches a phone."""
import datetime
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app import config
from app.routes import checkin_routes
from conftest import sign_in

STAFF = 218890328273321984
PLAYER = 555000111222333444
APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture
def desk(client, fake_db, monkeypatch):
    """One approved team with a captain signed in; `state` is what the database holds."""
    state = {"settings": {}, "me_in": None, "team_in": None}

    def setting(params):
        key = params[0]
        return {"v": state["settings"][key]} if key in state["settings"] else None

    ident = {"player_id": 7, "discord_id": PLAYER, "discord_name": "cap", "display_name": "Cap",
             "steam_id": "STEAM_0:1:1", "is_captain": 1, "team_id": 3, "team_name": "Tourist",
             "team_tag": "TRS", "seed": 1, "registered_by": None, "approved_at": None}
    fake_db.add("SELECT v FROM lan_settings WHERE k=%s", setting)
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "nein"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                lambda p: ident if p[0] == PLAYER else None)
    fake_db.add("SELECT checked_in_at FROM lan_players WHERE id=%s",
                lambda p: {"checked_in_at": state["me_in"]})
    fake_db.add("SELECT id, name, tag, checked_in_at, registered_by, approved_at FROM lan_teams",
                lambda p: [{"id": 3, "name": "Tourist", "tag": "TRS",
                            "checked_in_at": state["team_in"]}])
    fake_db.add("FROM lan_players WHERE team_id=%s",
                lambda p: [{"display_name": "Cap", "is_captain": 1, "checked_in_at": state["me_in"]},
                           *state.get("mates", [])])
    fake_db.add("FROM lan_players WHERE checked_in_at IS NOT NULL", [])
    monkeypatch.setattr(config, "settings", replace(config.settings, timezone="America/Denver"))
    fake_db.state = state
    return fake_db


def open_desk(desk):
    desk.state["settings"][checkin_routes.open_key()] = "1"


def checkin_writes(desk):
    return [(s, p) for s, p in desk.writes if "checked_in_at" in s]


def text(resp):
    assert resp.status_code == 200, resp.text[:300]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", resp.text))


# ── closed by default ────────────────────────────────────────────────────
def test_check_in_is_closed_until_staff_open_it(desk):
    assert checkin_routes.is_open() is False


@pytest.mark.parametrize("stored", ["0", "", "yes", "true", "2"])
def test_only_an_explicit_one_opens_it(desk, stored):
    desk.state["settings"][checkin_routes.open_key()] = stored
    assert checkin_routes.is_open() is False


def test_another_editions_open_desk_does_not_open_this_one(desk):
    assert config.edition() in checkin_routes.open_key()
    desk.state["settings"][checkin_routes.open_key("some-other-year")] = "1"
    desk.state["settings"]["checkin_open"] = "1"
    assert checkin_routes.is_open() is False


@pytest.mark.parametrize("path", ["/checkin/me", "/checkin/team"])
def test_a_check_in_while_closed_records_nothing_and_says_why(client, desk, path):
    sign_in(client, PLAYER)
    r = client.post(path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/checkin?closed=1")
    assert desk.writes == []
    assert "Check-in is not open yet" in text(client.get(r.headers["location"]))


@pytest.mark.parametrize("path", ["/checkin/me", "/checkin/team"])
def test_a_script_checking_in_while_closed_gets_a_409(client, desk, path):
    sign_in(client, PLAYER)
    r = client.post(path, headers={"accept": "application/json"}, follow_redirects=False)
    assert r.status_code == 409 and "not open yet" in r.json()["detail"]
    assert desk.writes == []


def test_the_closed_page_offers_no_check_in_button(client, desk):
    sign_in(client, PLAYER)
    page = client.get("/checkin")
    assert "/checkin/me" not in page.text and "/checkin/team" not in page.text
    assert "Check-in is not open yet" in text(page)


# ── open ─────────────────────────────────────────────────────────────────
def test_an_open_desk_records_the_check_in_in_utc(client, desk):
    open_desk(desk)
    sign_in(client, PLAYER)
    before = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)
    r = client.post("/checkin/me", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/checkin")
    [(sql, params)] = checkin_writes(desk)
    assert sql.startswith("UPDATE lan_players SET checked_in_at=%s")
    stamp = datetime.datetime.fromisoformat(params[0])
    assert before <= stamp <= before + datetime.timedelta(seconds=30)
    assert params[1] == 7


def test_a_second_press_never_moves_the_first_arrival(client, desk):
    open_desk(desk)
    sign_in(client, PLAYER)
    client.post("/checkin/me", follow_redirects=False)
    client.post("/checkin/team", follow_redirects=False)
    for sql, _ in checkin_writes(desk):
        assert sql.endswith("AND checked_in_at IS NULL"), sql


def test_still_needs_a_roster_row_when_open(client, desk):
    open_desk(desk)
    sign_in(client, 999)
    assert client.post("/checkin/me", follow_redirects=False).status_code == 401
    assert desk.writes == []


# ── receipt ──────────────────────────────────────────────────────────────
def test_receipt_time_is_on_the_venue_clock(desk):
    assert checkin_routes.receipt_time(datetime.datetime(2027, 6, 12, 0, 42, 5)) \
        == "6:42 PM MDT on 11 Jun"
    assert checkin_routes.receipt_time("2027-06-12 16:05:00") == "10:05 AM MDT on 12 Jun"


def test_receipt_time_follows_the_configured_zone(desk, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, timezone="America/New_York"))
    assert checkin_routes.receipt_time(datetime.datetime(2027, 6, 12, 0, 42)) \
        == "8:42 PM EDT on 11 Jun"


def test_a_checked_in_player_sees_when_and_no_second_button(client, desk):
    open_desk(desk)
    desk.state["me_in"] = datetime.datetime(2027, 6, 12, 0, 42)
    desk.state["mates"] = [{"display_name": "Rifle", "is_captain": 0, "is_sub": 0, "checked_in_at": None}]
    sign_in(client, PLAYER)
    page = client.get("/checkin")
    assert "You checked in at 6:42 PM MDT on 11 Jun" in text(page)
    assert 'action="http://testserver/checkin/me"' not in page.text
    assert "/checkin/team" in page.text  # the captain has not confirmed the team yet


def test_the_receipt_survives_staff_closing_the_desk(client, desk):
    desk.state["me_in"] = datetime.datetime(2027, 6, 12, 0, 42)
    sign_in(client, PLAYER)
    assert "You checked in at 6:42 PM MDT" in text(client.get("/checkin"))


def test_a_player_not_yet_in_gets_the_button_and_no_receipt(client, desk):
    open_desk(desk)
    sign_in(client, PLAYER)
    page = client.get("/checkin")
    assert "/checkin/me" in page.text
    assert "You checked in at" not in page.text


# ── the staff switch ─────────────────────────────────────────────────────
@pytest.mark.parametrize("path,action,value", [("/admin/checkin/open", "checkin_open", "1"),
                                               ("/admin/checkin/close", "checkin_close", "0")])
def test_the_switch_is_one_logged_transaction(client, desk, path, action, value):
    sign_in(client, STAFF)
    assert client.post(path, follow_redirects=False).status_code == 303
    [txn] = desk.txns
    assert txn[0].startswith("INSERT INTO lan_settings") and txn[1].startswith("INSERT INTO lan_admin_audit")
    setting, audit = desk.writes
    assert setting[1] == (checkin_routes.open_key(), value)
    assert audit[1][0] == STAFF and audit[1][2] == action
    assert audit[1][3] == f"setting:{checkin_routes.open_key()}" and audit[1][5] == value


@pytest.mark.parametrize("path", ["/admin/checkin/open", "/admin/checkin/close"])
def test_only_staff_can_throw_the_switch(client, desk, path):
    sign_in(client, PLAYER)
    assert client.post(path, follow_redirects=False).status_code == 403
    assert desk.writes == []


def test_staff_see_the_switch_and_the_public_do_not(client, desk):
    assert "/admin/checkin/open" not in client.get("/checkin").text
    sign_in(client, STAFF)
    assert "/admin/checkin/open" in client.get("/checkin").text
    open_desk(desk)
    page = client.get("/checkin").text
    assert "/admin/checkin/close" in page and "/admin/checkin/open" not in page


# ── phone ────────────────────────────────────────────────────────────────
def test_the_board_stacks_on_phones_so_the_status_stays_on_screen():
    from test_phone_layout import phone_blocks
    tpl = (APP / "templates" / "_checkin_public.html").read_text(encoding="utf-8")
    assert 'class="cells-wrap ci-board"' in tpl and 'class="ci-status ' in tpl
    phone = phone_blocks((APP / "static" / "site.css").read_text(encoding="utf-8"))
    assert re.search(r"table\.ci-board[^{]*\{[^}]*display:\s*block", phone)
    assert re.search(r"table\.ci-board thead\s*\{[^}]*display:\s*none", phone)
    assert re.search(r"td\.ci-status::before", phone)
