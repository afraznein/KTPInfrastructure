"""The old roster edit form changes a player's alias only. SteamID and Discord go
through the identity page, so neither can change without a reason, the collision
check and an audit row. SQLite stand-in; identifiers are synthetic."""
import pytest

from test_identity_fixes import (D_ONE, PRIMARY, SECOND, audit, cfg, field, post,  # noqa: F401
                                 row, sdb, staff)
from test_team_registration import OTHER, sign_in

EDIT = "/admin/player/edit"


def test_the_alias_still_saves_and_is_logged(staff, sdb, field):
    r = post(staff, EDIT, player_id=field["one"], display_name="one_")
    assert r.status_code == 303
    p = row(sdb, field["one"])
    assert (p["display_name"], p["steam_id"], p["discord_id"]) == ("one_", PRIMARY, D_ONE)
    [(_, action, target, old, new)] = audit(sdb)
    assert (action, target) == ("player_edit", f"player:{field['one']}")
    assert "one" in old and "one_" in new


def test_re_saving_the_same_alias_logs_nothing(staff, sdb, field):
    assert post(staff, EDIT, player_id=field["one"], display_name="one").status_code == 303
    assert audit(sdb) == []


@pytest.mark.parametrize("extra", [
    {"steam_id": "STEAM_0:0:77777"},
    {"steam_id": SECOND},                    # another player's SteamID
    {"discord_id": "500000000000000009"},
    {"discord_id": "500000000000000002"},    # another player's Discord
    {"discord_id": ""},                      # clearing was possible here too
    {"steam_id": PRIMARY, "discord_id": str(D_ONE)},   # a stale form, values unchanged
])
def test_steam_or_discord_on_the_old_form_is_refused_and_writes_nothing(staff, sdb, field, extra):
    r = post(staff, EDIT, player_id=field["one"], display_name="renamed", **extra)
    assert r.status_code == 400 and "identity" in r.text
    p = row(sdb, field["one"])
    assert (p["display_name"], p["steam_id"], p["discord_id"]) == ("one", PRIMARY, D_ONE)
    assert audit(sdb) == []


@pytest.mark.parametrize("who", [None, OTHER])
def test_only_staff_reach_the_old_form(client, sdb, field, who):
    client.cookies.clear()
    if who:
        sign_in(client, who)
    r = post(client, EDIT, player_id=field["one"], display_name="x")
    assert r.status_code == 403
    assert row(sdb, field["one"])["display_name"] == "one"
    assert audit(sdb) == []


def test_the_form_no_longer_offers_the_fields_and_links_the_identity_page():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "app" / "templates" / "admin_rosters.html").read_text(
        encoding="utf-8")
    start = html.index("url_for('admin_player_edit')")
    form = html[start:html.index("</form>", start)]
    assert 'name="display_name"' in form
    assert 'name="steam_id"' not in form and 'name="discord_id"' not in form
    assert "url_for('admin_identity_player', player_id=p.id)" in form
