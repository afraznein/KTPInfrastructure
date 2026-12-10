"""Rulings G17 (a) and G19 (b): rosters lock on their own date, at the event's
start when none is set, and new teams stop at the start; a team needs the
minimum roster to be seeded or drawn, and shows as short until it has it."""
import datetime

import pytest

from app import db, event_field, registration
from app import schedule as S
from test_team_registration import (  # noqa: F401  (fixtures)
    CAPTAIN, NEW, OTHER, PLAYER, accept, cfg, make_invite, post, register, sdb, sign_in)

UTC = datetime.timezone.utc
PAST_CLOSE = "2020-01-01T00:00:00+00:00"


def _when(days: float) -> datetime.datetime:
    return datetime.datetime.now(UTC) + datetime.timedelta(days=days)


def record(sdb, **cols):
    keys = ", ".join(["edition", *cols])
    marks = ", ".join("?" * (len(cols) + 1))
    sdb.execute(f"INSERT OR REPLACE INTO lan_editions ({keys}) VALUES ({marks})", (NEW, *cols.values()))


def lock_in(days: float) -> str:
    return _when(days).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def captain(client, sdb, cfg):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    return client


# ── G17: the roster window ───────────────────────────────────────────────
def test_rosters_stay_open_after_registration_closes_until_their_lock(captain, sdb, cfg):
    record(sdb, rosters_lock_at=lock_in(30))
    cfg(registration_closes=PAST_CLOSE)
    assert post(captain, "/register/invite", label="late").status_code == 303
    assert sdb.count("lan_invites") == 1
    sign_in(captain, OTHER)
    assert register(captain, name="Late team", steam="STEAM_0:1:77777").status_code == 400


def test_a_closed_switch_does_not_freeze_rosters_before_the_lock(captain, sdb, cfg):
    record(sdb, rosters_lock_at=lock_in(30))
    cfg(registration_enabled=False)
    assert post(captain, "/register/invite", label="late").status_code == 303


def test_once_the_lock_passes_the_roster_is_frozen_even_with_registration_open(captain, sdb, cfg):
    token = make_invite(captain)
    record(sdb, rosters_lock_at=lock_in(-1))
    r = post(captain, "/register/invite", label="late")
    assert r.status_code == 400 and "Rosters are locked" in r.text
    assert "Rosters are locked" in captain.get("/register").text
    sign_in(captain, PLAYER)
    assert accept(captain, token).status_code == 400
    assert sdb.count("lan_players", discord_id=PLAYER) == 0


def test_the_environment_lock_applies_when_the_record_sets_none(captain, sdb, cfg):
    cfg(roster_lock_at="2020-06-01T00:00:00+00:00")
    assert post(captain, "/register/invite", label="late").status_code == 400
    cfg(roster_lock_at=_when(30).isoformat())
    assert post(captain, "/register/invite", label="late").status_code == 303


def test_a_lock_without_an_offset_sets_nothing(sdb, cfg):
    cfg(roster_lock_at="2020-06-01 00:00")
    assert registration.rosters_lock_at() is None


def test_the_record_lock_wins_over_the_environment(sdb, cfg):
    cfg(roster_lock_at="2020-06-01T00:00:00+00:00")
    record(sdb, rosters_lock_at=lock_in(30))
    assert registration.rosters_locked() is False


def test_with_no_lock_set_rosters_lock_when_the_event_starts(captain, sdb, cfg):
    record(sdb, starts_on=_when(-1).date().isoformat(), ends_on=_when(1).date().isoformat())
    venue = datetime.timezone(datetime.timedelta(hours=-4))      # no zone recorded: the UTC-4 default
    assert registration.rosters_lock_at() == datetime.datetime.combine(
        _when(-1).date(), datetime.time(), venue)
    r = post(captain, "/register/invite", label="late")
    assert r.status_code == 400 and "Rosters are locked" in r.text


def test_new_teams_are_refused_from_the_events_start(client, sdb, cfg):
    record(sdb, starts_on=_when(-1).date().isoformat(), ends_on=_when(1).date().isoformat(),
           rosters_lock_at=lock_in(30))
    sign_in(client, OTHER)
    r = register(client, name="Walk-in")
    assert r.status_code == 400 and "closed when the event started" in r.text
    assert sdb.count("lan_teams") == 0


def test_before_the_start_new_teams_still_register(client, sdb, cfg):
    record(sdb, starts_on=_when(10).date().isoformat(), ends_on=_when(12).date().isoformat())
    sign_in(client, OTHER)
    assert register(client, name="Early").status_code == 303


def test_with_nothing_set_closing_registration_still_closes_rosters(captain, sdb, cfg):
    cfg(registration_closes=PAST_CLOSE)
    assert post(captain, "/register/invite", label="late").status_code == 400


# ── G19: the minimum roster ──────────────────────────────────────────────
def _team(sdb, name, players, approved=True):
    sdb.execute("INSERT INTO lan_teams (edition, name, registered_by, approved_at) VALUES (?, ?, 1, ?)",
                (NEW, name, "2027-01-01" if approved else None))
    tid = sdb.one("SELECT id FROM lan_teams WHERE name=?", name)["id"]
    for i in range(players):
        sdb.execute("INSERT INTO lan_players (edition, team_id, display_name) VALUES (?, ?, ?)",
                    (NEW, tid, f"{name}{i}"))
    return tid


@pytest.fixture
def field(sdb, cfg, monkeypatch):
    monkeypatch.setattr(event_field, "edition", lambda: NEW)
    return {"full": _team(sdb, "Full", 6), "short": _team(sdb, "Short", 5),
            "pending": _team(sdb, "Pending", 7, approved=False)}


def test_only_teams_with_the_minimum_roster_are_seeded_or_drawn(sdb, field):
    cond, params = event_field.seedable()
    ids = {r["id"] for r in db.query_all(f"SELECT id FROM lan_teams WHERE {cond}", params)}
    assert ids == {field["full"]}
    assert S.team_count(scheduled=False) == 1


def test_the_minimum_follows_lan_min_roster(sdb, cfg, field):
    cfg(min_roster=5)
    assert S.team_count(scheduled=False) == 2


def test_a_short_team_is_still_in_the_pre_draw_field(sdb, field):
    sdb.conn.execute("CREATE TABLE lan_schedule (edition TEXT, team_a_id INTEGER, team_b_id INTEGER)")
    cond, params = event_field.where()
    ids = {r["id"] for r in db.query_all(f"SELECT id FROM lan_teams WHERE {cond}", params)}
    assert field["short"] in ids


def test_staff_can_approve_a_short_team(client, sdb, cfg):
    from test_team_registration import ADMIN
    tid = _team(sdb, "Tiny", 1, approved=False)
    sign_in(client, ADMIN, "staff")
    assert post(client, "/admin/registration/approve", team_id=str(tid), approve="1").status_code == 303
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", tid)["approved_at"]


def test_the_teams_page_marks_a_short_team(client, sdb, field):
    page = client.get("/teams").text
    assert "5 of 6 players" in page
    assert page.count(" of 6 players") == 1
    assert "short (" not in page            # short of six before seeding is normal, not an error


def test_a_minimum_of_zero_turns_the_gate_and_the_badge_off(client, sdb, cfg, field):
    cfg(min_roster=0)
    assert S.team_count(scheduled=False) == 2
    assert " of 6 players" not in client.get("/teams").text
