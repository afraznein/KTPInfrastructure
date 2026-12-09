"""Registration terms and the edition record are set by master staff on the
site: staff values sit over the environment's defaults, every change is one
logged transaction, and terms that cannot be read close registration."""
import datetime
import zoneinfo
from dataclasses import replace

import pytest

from app import common, config, registration, templating, terms
from conftest import sign_in

MASTER = 218890328273321984          # in the default master list
STAFF = 700000000000000001           # staff, not master
PLAYER = 555000111222333444
ED = config.settings.edition
DENVER = zoneinfo.ZoneInfo("America/Denver")


def env(**kw):
    base = dict(registration_enabled=False, registration_closes="", roster_max=10, team_cap=None,
                seats=108, entry_fee="", edition_name="", timezone="")
    return replace(config.settings, **{**base, **kw})


@pytest.fixture
def store(fake_db, monkeypatch):
    """lan_settings and lan_editions as two dicts the fake answers from."""
    fake_db.settings = {}
    fake_db.editions = {}
    fake_db.add("SELECT s.k, s.v FROM lan_settings s",
                lambda p: [{"k": k, "v": v} for k, v in fake_db.settings.items() if k in p])
    fake_db.add("FROM lan_editions WHERE edition=%s", lambda p: fake_db.editions.get(p[0]))
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_admins ORDER BY added_at",
                [{"discord_id": STAFF, "label": "desk"}, {"discord_id": MASTER, "label": "nein"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    fake_db.vetoed = None
    fake_db.add("FROM lan_veto WHERE edition=%s", lambda p: fake_db.vetoed)
    return fake_db


def put(store, name, value, edition=ED):
    store.settings[terms.key(edition, name)] = value


def row(**kw):
    return {**{c: None for c in terms.EDITION_COLUMNS}, **kw}


def audits(fdb):
    return [p for sql, p in fdb.writes if sql.startswith("INSERT INTO lan_admin_audit")]


def settings_writes(fdb):
    return [p for sql, p in fdb.writes if sql.startswith("INSERT INTO lan_settings")]


# ── staff values over the environment's ──────────────────────────────────
def test_with_nothing_set_the_environment_values_apply(store):
    t = terms.of(env(registration_enabled=True, registration_closes="2027-05-01T00:00:00-06:00",
                     roster_max=9, team_cap=16, seats=90, entry_fee="$30"))
    assert (t.registration_enabled, t.registration_closes, t.roster_max, t.team_cap, t.seats,
            t.entry_fee) == (True, "2027-05-01T00:00:00-06:00", 9, 16, 90, "$30")
    assert t.readable and t.staff_set == frozenset()


def test_every_term_can_be_set_by_staff(store):
    for name, value in (("registration", "1"), ("closes", "2027-06-01T23:59-06:00"),
                        ("roster_max", "8"), ("team_cap", "20"), ("seats", "96"),
                        ("entry_fee", "$40 per player")):
        put(store, name, value)
    t = terms.of(env())
    assert (t.registration_enabled, t.registration_closes, t.roster_max, t.team_cap, t.seats,
            t.entry_fee) == (True, "2027-06-01T23:59-06:00", 8, 20, 96, "$40 per player")
    assert t.staff_set == frozenset(terms.TERM_NAMES)


def test_staff_can_close_what_the_environment_opens(store):
    put(store, "registration", "0")
    assert terms.of(env(registration_enabled=True)).registration_enabled is False


def test_staff_can_remove_a_close_date_and_a_cap_the_environment_sets(store):
    put(store, "closes", "none")
    put(store, "team_cap", "0")
    t = terms.of(env(registration_closes="2027-05-01T00:00:00-06:00", team_cap=16))
    assert t.registration_closes == "" and t.team_cap is None


@pytest.mark.parametrize("name,bad", [("registration", "yes"), ("roster_max", "0"),
                                      ("roster_max", "abc"), ("roster_max", "999"),
                                      ("team_cap", "-1"), ("seats", "0"), ("seats", "²")])
def test_a_stored_value_that_is_not_usable_leaves_the_default(store, name, bad):
    put(store, name, bad)
    t = terms.of(env(registration_enabled=True, roster_max=10, team_cap=12, seats=108))
    assert (t.registration_enabled, t.roster_max, t.team_cap, t.seats) == (True, 10, 12, 108)
    assert name not in t.staff_set


def test_an_emptied_value_goes_back_to_the_default(store):
    put(store, "roster_max", "")
    assert terms.of(env(roster_max=10)).roster_max == 10


def test_another_editions_terms_do_not_apply(store):
    put(store, "registration", "1", edition="some-other-year")
    put(store, "roster_max", "4", edition="some-other-year")
    t = terms.of(env())
    assert t.registration_enabled is False and t.roster_max == 10


def test_unreadable_terms_close_registration(store, monkeypatch):
    def boom(params):
        raise RuntimeError("db down")
    store.rules.insert(0, ("SELECT s.k, s.v FROM lan_settings s", boom))
    t = terms.of(env(registration_enabled=True))
    assert t.readable is False and t.registration_enabled is False
    monkeypatch.setattr(registration, "settings", env(registration_enabled=True))
    st = registration.status()
    assert st["open"] is False and "unavailable" in st["reason"]


# ── the readers follow the staff values ──────────────────────────────────
def test_status_and_the_seat_and_cap_checks_follow_staff_values(store, monkeypatch):
    monkeypatch.setattr(registration, "settings", env())
    assert registration.status()["open"] is False
    put(store, "registration", "1")
    put(store, "roster_max", "6")
    put(store, "team_cap", "2")
    put(store, "seats", "50")
    put(store, "entry_fee", "$40")
    st = registration.status()
    assert st["open"] is True and (st["roster_max"], st["team_cap"], st["entry_fee"]) == (6, 2, "$40")
    assert registration.roster_room_params(3)[-1] == 6
    store.add("SELECT COUNT(*) AS n FROM lan_teams", {"n": 2})
    store.rules.insert(0, ("COUNT(*)", {"n": 2, "c": 2}))
    assert registration.team_cap_reached() is True
    assert registration.team_insert_within_cap("A", "A", 1)[1][-1] == 2
    assert registration.seats()["total"] == 50


def test_a_staff_close_date_in_the_past_closes_registration(store, monkeypatch):
    monkeypatch.setattr(registration, "settings", env(registration_enabled=True))
    put(store, "closes", "2020-01-01T00:00-06:00")
    st = registration.status()
    assert st["open"] is False and st["reason"] == "Registration has closed."


def test_the_nav_switch_follows_the_staff_value(store, monkeypatch):
    monkeypatch.setattr(config, "settings", env())
    assert templating.registration_enabled() is False
    put(store, "registration", "1")
    put(store, "team_cap", "12")
    assert templating.registration_enabled() is True and templating.team_cap() == 12


# ── the edition record ───────────────────────────────────────────────────
def test_no_record_reads_as_nothing_set(store):
    e = terms.edition_record(ED)
    assert e == terms.Edition(key=ED) and e.map_pool == () and e.rosters_lock_at is None


def test_the_record_is_read_whole(store):
    store.editions[ED] = row(name="Philly 2027", starts_on=datetime.date(2027, 6, 11),
                             ends_on=datetime.date(2027, 6, 13), venue_name="Hall", venue_address="1 Main St",
                             timezone="America/Denver", map_pool="dod_anzio,dod_harrington",
                             server_count=5, rosters_lock_at=datetime.datetime(2027, 6, 2, 5, 59))
    e = terms.edition_record(ED)
    assert (e.name, e.starts_on, e.ends_on) == ("Philly 2027", datetime.date(2027, 6, 11), datetime.date(2027, 6, 13))
    assert (e.venue_name, e.venue_address, e.timezone, e.server_count) == ("Hall", "1 Main St", "America/Denver", 5)
    assert e.map_pool == ("dod_anzio", "dod_harrington")
    assert e.rosters_lock_at == datetime.datetime(2027, 6, 2, 5, 59, tzinfo=datetime.timezone.utc)


def test_the_name_and_zone_on_every_page_come_from_the_record_then_the_environment(store, monkeypatch):
    monkeypatch.setattr(config, "settings", env(edition_name="Env Name", timezone="America/New_York"))
    assert config.edition_name() == "Env Name"
    assert common.event_tz().key == "America/New_York"
    store.editions[ED] = row(name="Philly 2027", timezone="America/Denver")
    assert config.edition_name() == "Philly 2027"
    assert common.event_tz().key == "America/Denver"
    assert common.now_local(datetime.datetime(2027, 6, 12, 0, 42, tzinfo=datetime.timezone.utc)).endswith("MDT")


def test_an_unreadable_record_falls_back_rather_than_failing_the_page(store, monkeypatch):
    def boom(params):
        raise RuntimeError("no such table")
    store.rules.insert(0, ("FROM lan_editions WHERE edition=%s", boom))
    monkeypatch.setattr(config, "settings", env(edition_name="Env Name"))
    assert config.edition_name() == "Env Name"
    with pytest.raises(RuntimeError):
        terms.edition_record(ED, strict=True)


# ── reading the forms ────────────────────────────────────────────────────
def test_the_close_date_is_read_on_the_venue_clock_and_stored_with_its_offset():
    out, errors = terms.parse_terms({"closes": "2027-06-01  23:59"}, DENVER)
    assert errors == [] and out["closes"] == "2027-06-01T23:59-06:00"
    assert terms.parse_terms({"closes": "None"}, DENVER)[0]["closes"] == "none"


@pytest.mark.parametrize("form,why", [
    ({"registration": "maybe"}, "open, closed or the default"),
    ({"closes": "next friday"}, "close date must look like"),
    ({"roster_max": "0"}, "Roster max"), ({"roster_max": "31"}, "Roster max"),
    ({"team_cap": "65"}, "Team cap"), ({"seats": "many"}, "Seats"),
    ({"entry_fee": "x" * 61}, "entry fee"),
])
def test_a_bad_term_is_refused_with_a_reason(form, why):
    _, errors = terms.parse_terms(form, DENVER)
    assert len(errors) == 1 and why in errors[0]


def test_an_empty_terms_form_clears_everything():
    out, errors = terms.parse_terms({}, DENVER)
    assert errors == [] and out == {n: "" for n in terms.TERM_NAMES}


def test_the_edition_form_is_normalised():
    out, errors = terms.parse_edition({
        "name": "  Philly   2027 ", "starts_on": "2027-06-11", "ends_on": "2027-06-13",
        "venue_name": "Hall", "venue_address": "1 Main St", "timezone": "America/Denver",
        "map_pool": "dod_Anzio\ndod_harrington, dod_anzio", "server_count": "5",
        "rosters_lock_at": "2027-06-01 23:59"}, datetime.timezone.utc)
    assert errors == []
    assert out["name"] == "Philly 2027" and out["map_pool"] == "dod_anzio,dod_harrington"
    assert out["starts_on"] == datetime.date(2027, 6, 11) and out["server_count"] == 5
    # 23:59 in Denver (the zone in the same form), stored as UTC
    assert out["rosters_lock_at"] == datetime.datetime(2027, 6, 2, 5, 59)


@pytest.mark.parametrize("form,why", [
    ({"starts_on": "11/06/2027"}, "start date"),
    ({"starts_on": "2027-06-13", "ends_on": "2027-06-11"}, "before the start"),
    ({"timezone": "Mountain"}, "not a time zone"),
    ({"map_pool": "dod anzio; drop"}, "not a map name"),
    ({"server_count": "0"}, "server count"),
    ({"rosters_lock_at": "soon"}, "roster lock"),
])
def test_a_bad_edition_value_is_refused_with_a_reason(form, why):
    _, errors = terms.parse_edition(form, DENVER)
    assert errors and why in errors[0]


# ── who may open the page ────────────────────────────────────────────────
@pytest.mark.parametrize("who", [None, PLAYER, STAFF])
@pytest.mark.parametrize("method,path", [("get", "/admin/terms"), ("post", "/admin/terms/registration"),
                                         ("post", "/admin/terms/edition")])
def test_only_master_staff_reach_the_terms(client, store, who, method, path):
    if who:
        sign_in(client, who)
    r = getattr(client, method)(path, follow_redirects=False,
                                **({"data": {"registration": "1", "name": "X"}} if method == "post" else {}))
    assert r.status_code == 403
    assert store.writes == []


def test_master_staff_get_the_form_with_the_defaults_shown(client, store):
    sign_in(client, MASTER)
    r = client.get("/admin/terms")
    assert r.status_code == 200
    assert "Save registration terms" in r.text and "Save edition record" in r.text
    assert f"default {config.settings.roster_max}" in r.text


def test_the_registration_page_links_the_form_for_masters_only(client, store):
    store.add("FROM lan_teams WHERE edition=%s ORDER BY", [])
    store.add("END AS confirmed", [])
    store.add("COUNT(*)", {"n": 0, "c": 0})
    sign_in(client, STAFF)
    assert "/admin/terms" not in client.get("/admin/registration").text
    sign_in(client, MASTER)
    page = client.get("/admin/registration").text
    assert "/admin/terms" in page and "LAN_REGISTRATION" not in page


def test_the_staff_row_links_the_terms_for_masters_only(client, store):
    store.add("FROM lan_teams WHERE edition=%s ORDER BY", [])
    store.add("END AS confirmed", [])
    store.add("COUNT(*)", {"n": 0, "c": 0})

    def staffnav(page):
        start = page.index('<nav class="staffnav"')
        return page[start:page.index("</nav>", start)]
    sign_in(client, STAFF)
    assert "Edition and terms" not in staffnav(client.get("/admin/registration").text)
    sign_in(client, MASTER)
    assert ">Edition and terms</a>" in staffnav(client.get("/admin/registration").text)
    assert 'aria-current="page">Edition and terms</a>' in staffnav(client.get("/admin/terms").text)


def test_the_terms_page_names_the_edition_not_its_key(client, store, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2027",
                                                    edition_name="Philly 2027"))
    sign_in(client, MASTER)
    page = client.get("/admin/terms").text
    assert "<title>Edition and terms · Staff · Philly 2027 · WSDoD</title>" in page
    assert "apply to <strong>Philly 2027</strong> only" in page
    assert "philly-2027" not in page.split("<main", 1)[1] and "America/Denver" not in page


# ── saving the terms ─────────────────────────────────────────────────────
def test_each_changed_term_is_written_with_its_log_row_in_one_transaction(client, store):
    put(store, "roster_max", "10")
    sign_in(client, MASTER)
    r = client.post("/admin/terms/registration", follow_redirects=False,
                    data={"registration": "1", "roster_max": "8", "entry_fee": "$40 per player"})
    assert r.status_code == 303 and r.headers["location"].endswith("/admin/terms?saved=terms")
    [txn] = store.txns
    assert [s.split(" (")[0] for s in txn] == ["INSERT INTO lan_settings", "INSERT INTO lan_admin_audit"] * 3
    assert dict(settings_writes(store)) == {terms.key(ED, "registration"): "1",
                                            terms.key(ED, "roster_max"): "8",
                                            terms.key(ED, "entry_fee"): "$40 per player"}
    logged = {a[3]: (a[0], a[2], a[4], a[5]) for a in audits(store)}
    assert logged[f"setting:{terms.key(ED, 'roster_max')}"] == (MASTER, "terms_set", "10", "8")
    assert logged[f"setting:{terms.key(ED, 'registration')}"] == (MASTER, "terms_set", None, "1")


def test_saving_the_same_values_writes_nothing(client, store):
    put(store, "roster_max", "8")
    put(store, "registration", "1")
    sign_in(client, MASTER)
    r = client.post("/admin/terms/registration", follow_redirects=False,
                    data={"registration": "1", "roster_max": "8"})
    assert r.status_code == 303 and r.headers["location"].endswith("saved=same")
    assert store.writes == []


def test_emptying_a_box_clears_the_staff_value_and_logs_what_it_was(client, store):
    put(store, "team_cap", "16")
    sign_in(client, MASTER)
    client.post("/admin/terms/registration", data={"team_cap": ""}, follow_redirects=False)
    assert settings_writes(store) == [(terms.key(ED, "team_cap"), "")]
    [a] = audits(store)
    assert (a[2], a[4], a[5]) == ("terms_set", "16", None)


def test_a_bad_terms_form_saves_nothing_and_says_why(client, store):
    sign_in(client, MASTER)
    r = client.post("/admin/terms/registration", data={"registration": "1", "roster_max": "0"},
                    follow_redirects=False)
    assert r.status_code == 400 and "Roster max must be a whole number" in r.text
    assert store.writes == []


def test_terms_that_cannot_be_read_are_not_overwritten(client, store):
    def boom(params):
        raise RuntimeError("db down")
    store.rules.insert(0, ("SELECT s.k, s.v FROM lan_settings s", boom))
    sign_in(client, MASTER)
    r = client.post("/admin/terms/registration", data={"registration": "1"}, follow_redirects=False)
    assert r.status_code == 503 and store.writes == []


# ── saving the edition record ────────────────────────────────────────────
EDITION_FORM = {"name": "Philly 2027", "starts_on": "2027-06-11", "ends_on": "2027-06-13",
                "venue_name": "Hall", "venue_address": "1 Main St", "timezone": "America/Denver",
                "map_pool": "dod_anzio\ndod_harrington", "server_count": "5", "rosters_lock_at": ""}


def test_the_record_is_one_upsert_with_a_log_row_per_changed_field(client, store):
    store.editions[ED] = row(name="Philly 2027", venue_name="Old Hall")
    sign_in(client, MASTER)
    r = client.post("/admin/terms/edition", data=EDITION_FORM, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("saved=edition")
    [txn] = store.txns
    assert txn[0].startswith("INSERT INTO lan_editions (edition, name, starts_on") and "ON DUPLICATE KEY UPDATE" in txn[0]
    upsert = store.writes[0][1]
    assert upsert[0] == ED and upsert[1] == "Philly 2027" and upsert[2] == datetime.date(2027, 6, 11)
    logged = {a[3]: (a[2], a[4], a[5]) for a in audits(store)}
    assert f"edition:{ED}:name" not in logged                       # unchanged, so not logged
    assert logged[f"edition:{ED}:venue_name"] == ("edition_set", "Old Hall", "Hall")
    assert logged[f"edition:{ED}:timezone"] == ("edition_set", None, "America/Denver")
    assert set(logged) == {f"edition:{ED}:{c}" for c in ("starts_on", "ends_on", "venue_name",
                                                          "venue_address", "timezone", "map_pool",
                                                          "server_count")}


def test_resaving_the_record_unchanged_writes_nothing(client, store):
    store.editions[ED] = row(name="Philly 2027", starts_on=datetime.date(2027, 6, 11),
                             ends_on=datetime.date(2027, 6, 13), venue_name="Hall",
                             venue_address="1 Main St", timezone="America/Denver",
                             map_pool="dod_anzio,dod_harrington", server_count=5)
    sign_in(client, MASTER)
    r = client.post("/admin/terms/edition", data=EDITION_FORM, follow_redirects=False)
    assert r.headers["location"].endswith("saved=same") and store.writes == []


def test_the_pool_is_refused_once_a_veto_has_started(client, store):
    store.editions[ED] = row(map_pool="dod_anzio,dod_flash")
    store.vetoed = {"v": 1}
    sign_in(client, MASTER)
    r = client.post("/admin/terms/edition", data=EDITION_FORM, follow_redirects=False)
    assert r.status_code == 400 and "cannot change once a veto has started" in r.text
    assert store.writes == []
    store.vetoed = None                                              # control: no veto, same form saves
    r = client.post("/admin/terms/edition", data=EDITION_FORM, follow_redirects=False)
    assert r.status_code == 303 and store.writes


def test_other_fields_still_save_while_a_veto_runs(client, store):
    store.editions[ED] = row(map_pool="dod_anzio,dod_harrington")
    store.vetoed = {"v": 1}
    sign_in(client, MASTER)
    r = client.post("/admin/terms/edition", data=EDITION_FORM, follow_redirects=False)
    assert r.status_code == 303 and store.writes


def test_the_roster_lock_is_stored_in_utc(client, store):
    sign_in(client, MASTER)
    client.post("/admin/terms/edition", follow_redirects=False,
                data={**EDITION_FORM, "rosters_lock_at": "2027-06-01 23:59"})
    assert store.writes[0][1][-1] == datetime.datetime(2027, 6, 2, 5, 59)


def test_a_bad_record_saves_nothing_and_keeps_what_was_typed(client, store):
    sign_in(client, MASTER)
    r = client.post("/admin/terms/edition", data={**EDITION_FORM, "timezone": "Mountain"},
                    follow_redirects=False)
    assert r.status_code == 400 and "not a time zone" in r.text and 'value="Mountain"' in r.text
    assert store.writes == []


def test_a_record_that_cannot_be_read_is_not_overwritten(client, store):
    def boom(params):
        raise RuntimeError("no such table")
    sign_in(client, MASTER)
    store.rules.insert(0, ("FROM lan_editions WHERE edition=%s", boom))
    r = client.post("/admin/terms/edition", data=EDITION_FORM, follow_redirects=False)
    assert r.status_code == 503 and store.writes == []
