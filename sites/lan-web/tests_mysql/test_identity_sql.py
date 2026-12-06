"""Identity fixes and paid marks against real MySQL: the guarded audit
insert, the generated alias key, and edition scoping."""
import pytest

from app import db, identity, paid
from mysql_helpers import EDITION, OTHER_EDITION, make_player, make_team, one, rows

STEAM_A, STEAM_B, STEAM_C = "STEAM_0:1:11111", "STEAM_0:0:22222", "STEAM_0:1:33333"
ALT = "STEAM_0:1:44444"
P1, P2 = 100000000000000921, 100000000000000922


@pytest.fixture
def roster():
    t = make_team("Alpha")
    return make_player(t, "one", STEAM_A, P1), make_player(t, "two", STEAM_B, P2)


def audit(action):
    return rows("SELECT target, old_value, new_value FROM lan_admin_audit WHERE action=%s "
                "ORDER BY id", action)


def test_an_alternate_is_added_with_its_audit_row(staff_request, roster):
    one_id, _ = roster
    identity.add_alias(staff_request, 1, one_id, ALT, "second account")
    assert rows("SELECT player_id, steam_id FROM lan_player_aliases") == [
        {"player_id": one_id, "steam_id": ALT}]
    assert [a["target"] for a in audit("player_alias_add")] == [f"player:{one_id}"]


def test_two_live_alternates_for_one_steam_id_are_refused_by_the_key(staff_request, roster):
    one_id, two_id = roster
    identity.add_alias(staff_request, 1, one_id, ALT, "second account")
    with pytest.raises(Exception):
        db.execute_all([("INSERT INTO lan_player_aliases (edition, player_id, steam_id, reason, "
                         "created_by) VALUES (%s,%s,%s,%s,%s)",
                         (EDITION, two_id, ALT, "race", 1))])
    assert len(rows("SELECT id FROM lan_player_aliases")) == 1


def test_a_revoked_alternate_frees_the_steam_id_and_logs_once(staff_request, roster):
    one_id, two_id = roster
    identity.add_alias(staff_request, 1, one_id, ALT, "second account")
    alias_id = one("SELECT id FROM lan_player_aliases")["id"]
    identity.revoke_alias(staff_request, 1, alias_id, "wrong player")
    identity.revoke_alias(staff_request, 1, alias_id, "double click")
    assert len(audit("player_alias_revoke")) == 1
    assert one("SELECT active_steam_id FROM lan_player_aliases WHERE id=%s",
               alias_id)["active_steam_id"] is None

    identity.add_alias(staff_request, 1, two_id, ALT, "now theirs")
    assert len(rows("SELECT id FROM lan_player_aliases WHERE steam_id=%s", ALT)) == 2


def test_a_rebind_writes_the_change_and_its_record_together(staff_request, roster):
    one_id, _ = roster
    identity.rebind_steam(staff_request, one_id, STEAM_C, "typo at sign-up")
    assert one("SELECT steam_id FROM lan_players WHERE id=%s", one_id)["steam_id"] == STEAM_C
    logged = audit("player_rebind_steam")
    assert len(logged) == 1 and logged[0]["old_value"].startswith(STEAM_A)


def test_a_paid_mark_twice_logs_one_change(staff_request, roster):
    one_id, _ = roster
    paid.set_paid(staff_request, 1, one_id, True)
    paid.set_paid(staff_request, 1, one_id, True)
    assert one("SELECT paid_at FROM lan_players WHERE id=%s", one_id)["paid_at"] is not None
    assert len(audit("player_paid")) == 1


def test_a_paid_mark_never_reaches_another_edition(staff_request):
    past = make_player(make_team("Past", edition=OTHER_EDITION), "old", STEAM_A, P1,
                       edition=OTHER_EDITION)
    paid.set_paid(staff_request, 1, past, True)
    assert one("SELECT paid_at FROM lan_players WHERE id=%s", past)["paid_at"] is None
    assert audit("player_paid") == []
