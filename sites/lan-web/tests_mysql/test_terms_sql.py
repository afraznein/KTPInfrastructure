"""The terms and the edition record against real MySQL: the settings upsert,
the lan_editions upsert 0032 makes possible, and what the readers get back."""
import datetime

import pytest

from app import db, terms
from mysql_helpers import EDITION, STAFF, one, rows, sign_in


@pytest.fixture(autouse=True)
def empty():
    def wipe():
        db.execute("DELETE FROM lan_editions")
        db.execute("DELETE FROM lan_settings WHERE k LIKE %s", ("terms:%",))
    wipe()
    yield
    wipe()


@pytest.fixture
def master(client, edition, monkeypatch):
    import sys
    from dataclasses import replace
    s = replace(edition, master_admin_discord_ids=frozenset({STAFF}))
    for name, mod in list(sys.modules.items()):
        if (name == "app" or name.startswith("app.")) and getattr(mod, "settings", None) is edition:
            monkeypatch.setattr(mod, "settings", s)
    sign_in(client, STAFF)
    return client


def test_terms_round_trip_and_close_registration(master, edition):
    assert terms.of(edition).registration_enabled is True
    r = master.post("/admin/terms/registration", follow_redirects=False,
                    data={"registration": "0", "roster_max": "8", "team_cap": "12",
                          "entry_fee": "$40 per player", "closes": "2027-06-01 23:59"})
    assert r.status_code == 303
    t = terms.of(edition)
    assert (t.registration_enabled, t.roster_max, t.team_cap, t.entry_fee) == (False, 8, 12, "$40 per player")
    assert t.registration_closes.startswith("2027-06-01T23:59")
    assert one("SELECT COUNT(*) AS c FROM lan_admin_audit WHERE action='terms_set'")["c"] == 5
    # the same form again is no change
    master.post("/admin/terms/registration", follow_redirects=False,
                data={"registration": "0", "roster_max": "8", "team_cap": "12",
                      "entry_fee": "$40 per player", "closes": "2027-06-01 23:59"})
    assert one("SELECT COUNT(*) AS c FROM lan_admin_audit WHERE action='terms_set'")["c"] == 5


def test_the_edition_record_upserts_one_row(master):
    form = {"name": "Denver 2027", "starts_on": "2027-06-11", "ends_on": "2027-06-13",
            "venue_name": "Hall", "venue_address": "1 Main St", "timezone": "America/Denver",
            "map_pool": "dod_anzio\ndod_harrington", "server_count": "5",
            "rosters_lock_at": "2027-06-01 23:59"}
    assert master.post("/admin/terms/edition", data=form, follow_redirects=False).status_code == 303
    e = terms.edition_record(EDITION)
    assert (e.name, e.starts_on, e.ends_on) == ("Denver 2027", datetime.date(2027, 6, 11), datetime.date(2027, 6, 13))
    assert e.map_pool == ("dod_anzio", "dod_harrington") and e.server_count == 5
    assert e.rosters_lock_at == datetime.datetime(2027, 6, 2, 5, 59, tzinfo=datetime.timezone.utc)
    first = one("SELECT COUNT(*) AS c FROM lan_admin_audit WHERE action='edition_set'")["c"]
    assert first == 9
    # unchanged: no write; one field changed: one more log row, still one record
    master.post("/admin/terms/edition", data=form, follow_redirects=False)
    master.post("/admin/terms/edition", data={**form, "venue_name": "Other Hall"}, follow_redirects=False)
    assert one("SELECT COUNT(*) AS c FROM lan_admin_audit WHERE action='edition_set'")["c"] == first + 1
    assert [r["venue_name"] for r in rows("SELECT venue_name FROM lan_editions")] == ["Other Hall"]
