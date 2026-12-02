"""Identity fixes, paid marks and the event reset against real MySQL: the
guarded audit insert, the generated alias key, and edition scoping."""
import importlib.util
import sys
from pathlib import Path

import pytest

from app import db, identity, paid, seeding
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


# ── the reset's statements run as written ─────────────────────────────────
def _reset_tool():
    path = Path(__file__).resolve().parents[1] / "tools" / "reset_for_event.py"
    spec = importlib.util.spec_from_file_location("reset_for_event_sql", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["reset_for_event_sql"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_reset_turns_reveals_off_and_clears_only_this_editions_check_ins(edition, monkeypatch):
    reset = _reset_tool()
    monkeypatch.setattr(reset, "settings", edition)
    now = make_player(make_team("Alpha"), "now", STEAM_A, P1)
    past = make_player(make_team("Past", edition=OTHER_EDITION), "old", STEAM_B, P2,
                       edition=OTHER_EDITION)
    db.execute("UPDATE lan_players SET checked_in_at=NOW()")
    keys = sorted(seeding.flag_key(f) for f in seeding.PUBLISH_FLAGS)
    past_stats = seeding.flag_key("stats_published", OTHER_EDITION)
    for key in keys + [past_stats]:
        seeding.set_setting(key, "1")
    seeding.set_setting("active_draw", "random")
    try:
        with db.get_conn() as conn, conn.cursor() as cur:
            for sql, params in reset.statements():
                cur.execute(sql, params)

        for key in keys:
            assert seeding.get_setting(key) == "0", key
        assert f"stats_published:{EDITION}" in keys
        assert seeding.get_setting(past_stats) == "1"
        assert seeding.get_setting("active_draw") is None
        assert one("SELECT checked_in_at FROM lan_players WHERE id=%s", now)["checked_in_at"] is None
        assert one("SELECT checked_in_at FROM lan_players WHERE id=%s", past)["checked_in_at"]
    finally:
        db.execute("DELETE FROM lan_settings WHERE k IN ('active_draw',"
                   + ",".join(f"'{k}'" for k in keys + [past_stats]) + ")")
