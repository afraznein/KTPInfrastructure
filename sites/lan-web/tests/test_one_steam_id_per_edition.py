"""One Steam account, one roster row per edition, however the id is spelled."""
import re
from pathlib import Path

import pytest

from app import identity, registration, sheet
from app.routes import admin_routes

from test_team_registration import ADMIN, NEW, sign_in  # noqa: F401
from test_identity_fixes import cfg as _cfg, field, sdb  # noqa: F401  (fixtures)

@pytest.fixture
def cfg(_cfg, monkeypatch):
    from app import registration as reg_mod
    monkeypatch.setattr(admin_routes, "settings", reg_mod.settings)


MIG = Path(__file__).resolve().parent.parent / "migrations" / "0027_one_steam_id_per_edition.sql"
CHECK = Path(__file__).resolve().parent.parent / "tools" / "check_duplicate_steam_ids.sql"
ACCOUNT = "STEAM_0:1:424242"
ID64 = str(registration.STEAM_ID64_BASE + 424242 * 2 + 1)


@pytest.mark.parametrize("typed", [ACCOUNT, "STEAM_1:1:424242", "1:1:424242", "0:1:424242",
                                   ID64, f"`{ACCOUNT}`", f" '{ACCOUNT}' "])
def test_every_staff_spelling_coerces_to_the_registration_form(typed):
    r = registration.coerce_steam_id(typed)
    assert r.ok and r.legacy == ACCOUNT


@pytest.mark.parametrize("typed", ["0:1", "STEAM_0:2:1", "7656", "abc", "STEAM_0:1:x"])
def test_junk_does_not_coerce(typed):
    assert not registration.coerce_steam_id(typed).ok


def test_the_key_is_shared_by_every_spelling():
    keys = {registration.steam_key(v) for v in (ACCOUNT, "STEAM_1:1:424242", ID64, "1:1:424242")}
    assert keys == {"1:424242"}
    assert identity.steam_key is registration.steam_key


def test_the_y_digit_still_names_a_different_account():
    assert registration.steam_key("STEAM_0:0:424242") != registration.steam_key(ACCOUNT)


def test_staff_steam_refuses_an_unreadable_id():
    with pytest.raises(admin_routes.HTTPException) as e:
        admin_routes._staff_steam("0:1")
    assert e.value.status_code == 400


def test_registration_sees_a_staff_added_steam_1_spelling(sdb, cfg, field):
    """The case the report names: staff stored one spelling, a registrant types another."""
    sdb.conn.execute("UPDATE lan_players SET steam_id='STEAM_1:1:424242' WHERE id=?",
                     (field["one"],))
    assert registration.steam_taken(ACCOUNT)
    assert registration.steam_taken(ID64)
    assert not registration.steam_taken("STEAM_0:0:424242")


def test_staff_add_refuses_a_steam_id_already_on_a_roster(client, sdb, cfg, field):
    sdb.conn.execute("UPDATE lan_players SET steam_id=? WHERE id=?", (ACCOUNT, field["one"]))
    team = sdb.one("SELECT team_id FROM lan_players WHERE id=?", field["one"])["team_id"]
    sign_in(client, ADMIN)
    before = sdb.count("lan_players")
    r = client.post("/admin/player/add", data={"team_id": str(team), "display_name": "dup",
                                                "steam_id": ID64}, follow_redirects=False)
    assert r.status_code == 400
    assert sdb.count("lan_players") == before


def test_staff_add_stores_the_normalised_form(client, sdb, cfg, field):
    team = sdb.one("SELECT team_id FROM lan_players WHERE id=?", field["one"])["team_id"]
    sign_in(client, ADMIN)
    r = client.post("/admin/player/add", data={"team_id": str(team), "display_name": "new",
                                                "steam_id": "1:0:777"}, follow_redirects=False)
    assert r.status_code == 303
    assert sdb.one("SELECT steam_id FROM lan_players WHERE display_name='new'")["steam_id"] \
        == "STEAM_0:0:777"


def test_the_migration_keys_steam_by_edition():
    sql = MIG.read_text(encoding="utf-8")
    assert re.search(r"ADD UNIQUE KEY uq_lan_players_edition_steam \(edition, steam_key\)", sql)
    assert "STORED" in sql


def test_the_check_and_the_migration_compute_the_same_key():
    case = lambda text: re.search(r"CASE(.*?)END", text, re.S).group(1)
    norm = lambda t: " ".join(t.replace("ELSE NULL", "").split())
    assert norm(case(MIG.read_text(encoding="utf-8"))) == norm(case(CHECK.read_text(encoding="utf-8")))


def test_the_check_is_read_only():
    body = "\n".join(l for l in CHECK.read_text(encoding="utf-8").splitlines()
                     if not l.lstrip().startswith("--")).upper()
    for verb in ("INSERT", "UPDATE", "DELETE", "ALTER", "DROP", "CREATE", "TRUNCATE"):
        assert not re.search(rf"\b{verb}\b", body)


@pytest.mark.parametrize("v", ["=SUM(1)", "+1", "-1", "@x", "\tx", "\rx"])
def test_one_sheet_guard_for_every_export(v):
    assert sheet.safe_cell(v) == "'" + v
    assert sheet.safe_cell("plain") == "plain" and sheet.safe_cell(None) == ""
