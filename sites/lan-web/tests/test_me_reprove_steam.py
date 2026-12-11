"""A rostered player can replace their own SteamID with one a Steam sign-in
proved, until rosters lock; the change is logged and nothing else moves."""
import datetime

import pytest

from app import terms
from app.config import settings
from conftest import prove_steam, sign_in

PLAYER = 555000111222333444
OTHER_STEAM = "STEAM_0:1:4242"
UTC = datetime.timezone.utc


@pytest.fixture
def roster(fake_db):
    fake_db.lock = None
    fake_db.verified = None
    fake_db.taken = []
    ident = {"player_id": 7, "discord_id": PLAYER, "discord_name": "disc", "display_name": "rifle",
             "steam_id": "STEAM_0:1:1", "is_captain": 0, "team_id": 3, "team_name": "Tourist",
             "team_tag": "TRS", "seed": 1, "registered_by": None, "approved_at": None}
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id",
                lambda p: ident if p[0] == PLAYER else None)
    fake_db.add("FROM lan_editions WHERE edition=%s",
                lambda p: {**{c: None for c in terms.EDITION_COLUMNS}, "rosters_lock_at": fake_db.lock})
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    fake_db.add("SELECT v FROM lan_settings", None)
    fake_db.add("SELECT steam_verified_at FROM lan_players", lambda p: {"steam_verified_at": fake_db.verified})
    fake_db.add("SELECT id, display_name, steam_id FROM lan_players WHERE edition", lambda p: fake_db.taken)
    fake_db.add("FROM lan_player_aliases a JOIN lan_players p", [])
    return fake_db


def post(client):
    return client.post("/me/steam", follow_redirects=False)


def test_a_proven_steamid_replaces_the_typed_one_in_one_logged_transaction(client, roster):
    sign_in(client, PLAYER, "disc")
    prove_steam(client, OTHER_STEAM)
    r = post(client)
    assert r.status_code == 303 and r.headers["location"].endswith("/me?steam=1")
    [txn] = roster.txns
    update, audit = roster.writes
    assert update[0].startswith("UPDATE lan_players SET steam_id=%s, steam_verified_at=NOW() "
                                "WHERE id=%s AND edition=%s AND steam_id=%s")
    assert update[1] == (OTHER_STEAM, 7, settings.edition, "STEAM_0:1:1")
    assert audit[0].startswith("INSERT INTO lan_admin_audit") and "FROM lan_players WHERE" in audit[0]
    assert audit[1][:6] == (PLAYER, "disc", "player_steam_self", "player:7",
                            "STEAM_0:1:1 (not proven)", f"{OTHER_STEAM} (Steam sign-in)")


def test_the_proof_is_spent_once_saved(client, roster):
    sign_in(client, PLAYER, "disc")
    prove_steam(client, OTHER_STEAM)
    post(client)
    r = post(client)
    assert r.status_code == 400 and "Sign in through Steam first" in r.text
    assert len(roster.txns) == 1


def test_without_a_steam_sign_in_nothing_is_written(client, roster):
    sign_in(client, PLAYER, "disc")
    r = post(client)
    assert r.status_code == 400 and roster.writes == []


def test_a_stale_steam_sign_in_is_not_enough(client, roster):
    from app import steam_openid
    sign_in(client, PLAYER, "disc")
    prove_steam(client, OTHER_STEAM, age=steam_openid.PROOF_TTL + 5)
    assert post(client).status_code == 400 and roster.writes == []


def test_once_rosters_lock_the_steamid_cannot_be_changed(client, roster):
    roster.lock = datetime.datetime.now(UTC).replace(tzinfo=None) - datetime.timedelta(minutes=1)
    sign_in(client, PLAYER, "disc")
    prove_steam(client, OTHER_STEAM)
    r = post(client)
    assert r.status_code == 403 and "Rosters are locked" in r.text and roster.writes == []
    assert "/me/steam" not in client.get("/me").text


def test_a_steamid_another_player_holds_is_refused(client, roster):
    roster.taken = [{"id": 99, "display_name": "someone", "steam_id": OTHER_STEAM}]
    sign_in(client, PLAYER, "disc")
    prove_steam(client, OTHER_STEAM)
    r = post(client)
    assert r.status_code == 409 and "already on a roster" in r.text and roster.writes == []
    assert "someone" not in r.text


@pytest.mark.parametrize("who", [None, 999])
def test_only_a_rostered_player_can_save_one(client, roster, who):
    if who:
        sign_in(client, who)
    assert post(client).status_code == 401 and roster.writes == []


def test_the_profile_page_offers_steam_then_the_save(client, roster):
    sign_in(client, PLAYER, "disc")
    page = client.get("/me").text
    assert "/steam/start?next=/me" in page and "/me/steam" not in page
    prove_steam(client, OTHER_STEAM)
    page = client.get("/me").text
    assert "/me/steam" in page and OTHER_STEAM in page and "data-confirm" in page
