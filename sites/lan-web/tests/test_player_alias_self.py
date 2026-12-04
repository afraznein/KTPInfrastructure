"""A rostered player can change their own alias until rosters lock; every
change is logged; a SteamID is never changed here."""
import datetime
from dataclasses import replace

import pytest

from app import config, registration, terms
from conftest import sign_in

PLAYER = 555000111222333444
ED = config.settings.edition
UTC = datetime.timezone.utc


@pytest.fixture
def roster(fake_db):
    fake_db.lock = None
    ident = {"player_id": 7, "discord_id": PLAYER, "discord_name": "disc", "display_name": "rifle",
             "steam_id": "STEAM_0:1:1", "is_captain": 0, "team_id": 3, "team_name": "Tourist",
             "team_tag": "TRS", "seed": 1, "registered_by": None, "approved_at": None}
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                lambda p: ident if p[0] == PLAYER else None)
    fake_db.add("FROM lan_editions WHERE edition=%s",
                lambda p: {**{c: None for c in terms.EDITION_COLUMNS}, "rosters_lock_at": fake_db.lock})
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    fake_db.add("SELECT v FROM lan_settings", None)
    return fake_db


def post(client, **data):
    return client.post("/me/alias", data=data, follow_redirects=False)


def past():
    return datetime.datetime.now(UTC).replace(tzinfo=None) - datetime.timedelta(minutes=1)


def future():
    return datetime.datetime.now(UTC).replace(tzinfo=None) + datetime.timedelta(days=30)


# ── the lock ─────────────────────────────────────────────────────────────
def test_with_no_lock_time_set_rosters_are_not_locked(roster):
    assert registration.rosters_lock_at() is None and registration.rosters_locked() is False


def test_rosters_lock_when_the_edition_records_time_passes(roster):
    roster.lock = datetime.datetime(2027, 6, 2, 5, 59)
    assert registration.rosters_locked(datetime.datetime(2027, 6, 2, 5, 58, tzinfo=UTC)) is False
    assert registration.rosters_locked(datetime.datetime(2027, 6, 2, 5, 59, tzinfo=UTC)) is True


# ── changing it ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("lock", [None, "future"])
def test_a_player_changes_their_own_alias_in_one_logged_transaction(client, roster, lock):
    roster.lock = future() if lock else None
    sign_in(client, PLAYER, "disc")
    r = post(client, display_name="  Rifle   Man ")
    assert r.status_code == 303 and r.headers["location"].endswith("/me?alias=1")
    [txn] = roster.txns
    assert txn[0].startswith("UPDATE lan_players SET display_name=%s WHERE id=%s AND edition=%s")
    assert roster.writes[0][1] == ("Rifle Man", 7, ED)
    audit = roster.writes[1][1]
    assert (audit[0], audit[1], audit[2], audit[3], audit[4], audit[5]) == (
        PLAYER, "disc", "player_alias_self", "player:7", "rifle", "Rifle Man")


def test_once_rosters_lock_the_alias_cannot_be_changed(client, roster):
    roster.lock = past()
    sign_in(client, PLAYER, "disc")
    r = post(client, display_name="Rifle Man")
    assert r.status_code == 403 and "Rosters are locked" in r.text
    assert roster.writes == []
    assert "/me/alias" not in client.get("/me").text


def test_the_same_alias_is_not_a_change(client, roster):
    sign_in(client, PLAYER, "disc")
    assert post(client, display_name="rifle").status_code == 303
    assert roster.writes == []


def test_an_empty_alias_is_refused(client, roster):
    sign_in(client, PLAYER, "disc")
    r = post(client, display_name="   ")
    assert r.status_code == 400 and "alias is required" in r.text and roster.writes == []


def test_a_long_alias_is_cut_to_the_column(client, roster):
    sign_in(client, PLAYER, "disc")
    post(client, display_name="x" * 200)
    assert len(roster.writes[0][1][0]) == 64


@pytest.mark.parametrize("field", ["steam_id", "discord_id"])
def test_a_steamid_or_discord_change_is_refused_outright(client, roster, field):
    sign_in(client, PLAYER, "disc")
    r = post(client, display_name="Rifle Man", **{field: "STEAM_0:1:999"})
    assert r.status_code == 400 and roster.writes == []


def test_the_update_only_ever_writes_the_alias_column(client, roster):
    sign_in(client, PLAYER, "disc")
    post(client, display_name="Rifle Man")
    assert [s for s, _ in roster.writes if s.startswith("UPDATE")] == [
        "UPDATE lan_players SET display_name=%s WHERE id=%s AND edition=%s"]


@pytest.mark.parametrize("who", [None, 999])
def test_only_a_rostered_player_can_change_an_alias(client, roster, who):
    if who:
        sign_in(client, who)
    assert post(client, display_name="x").status_code == 401 and roster.writes == []


# ── the page ─────────────────────────────────────────────────────────────
def test_the_profile_page_offers_the_form_and_says_until_when(client, roster, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, timezone="America/Denver"))
    sign_in(client, PLAYER, "disc")
    page = client.get("/me").text
    assert "/me/alias" in page and 'value="rifle"' in page and "until staff lock rosters" in page
    roster.lock = datetime.datetime(2099, 6, 2, 5, 59)
    page = client.get("/me").text
    assert "until rosters lock on" in page and "01 Jun 2099, 23:59 MDT" in page
