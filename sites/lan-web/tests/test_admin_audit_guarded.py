"""The guarded audit insert is built in one place, so a caller never re-derives
the column list by cutting up another module's SQL."""
from pathlib import Path
from types import SimpleNamespace

from app import admin_audit

APP = Path(__file__).resolve().parent.parent / "app"


def _req(uid=111, name="staff"):
    return SimpleNamespace(session={"discord_id": uid, "discord_name": name})


def test_the_guarded_form_selects_the_same_values_the_plain_form_inserts():
    plain_sql, plain = admin_audit.stmt_request(_req(), "player_paid", "player:7", "unpaid", "paid")
    sql, params = admin_audit.guarded_stmt_request(
        _req(), "player_paid", "player:7", "unpaid", "paid",
        table="lan_players", where="id=%s AND edition=%s", where_params=(7, "philly-2027"))
    head = plain_sql[:plain_sql.index(" VALUES ")]
    assert sql.startswith(head + " SELECT ")
    assert sql.endswith(" FROM lan_players WHERE id=%s AND edition=%s")
    assert params == (*plain, 7, "philly-2027")
    assert sql.count("%s") == len(params)


def test_the_guarded_form_truncates_like_the_plain_one():
    _, params = admin_audit.guarded_stmt_request(
        _req(name="n" * 300), "a" * 100, "t" * 400, None, None,
        table="lan_players", where="id=%s", where_params=(1,))
    assert len(params[1]) == 96 and len(params[2]) == 48 and len(params[3]) == 160


def test_no_module_splits_the_audit_sql_any_more():
    offenders = [p.name for p in APP.rglob("*.py")
                 if 'split(" VALUES ")' in p.read_text(encoding="utf-8")]
    assert offenders == []
