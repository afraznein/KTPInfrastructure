"""An edition's weekend format as data: how many group rounds, which day each
plays on, 75-minute slots, an unofficial Friday block, and a best-of-three
Play-in on the group day's evening. Ids here are synthetic."""
import datetime
import json
import re
from dataclasses import replace

import pytest

from app import bracket, config, event_format, ics, seeding, stations, team_matches
from app import schedule as S
from conftest import sign_in

FRI, SAT, SUN = datetime.date(2027, 7, 16), datetime.date(2027, 7, 17), datetime.date(2027, 7, 18)
DAYS = ics.Days("philly-2027", "Philly 2027", "", SAT, SUN, (FRI,))
FMT = event_format.FORMATS["philly-2027"]
KEY = event_format.setting_name("philly-2027")
STAFF = 900000000000000002
TEAMS = [{"id": 100 + s, "name": f"Team {s}", "tag": f"T{s}", "seed": s} for s in range(1, 15)]


def _clock(minutes):
    h, m = divmod(minutes, 60)
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _min(label):
    return S.parse_clock(label)


@pytest.fixture
def ed(monkeypatch):
    """The running edition is philly-2027, dated Friday to Sunday, 14 teams, 7 at once."""
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2027"))
    settings = {}
    monkeypatch.setattr(seeding, "get_setting",
                        lambda key, default=None, ed=None: settings.get(key, default))
    monkeypatch.setattr(ics, "days", lambda: DAYS)
    monkeypatch.setattr(stations, "capacity", lambda: 7)
    monkeypatch.setattr(stations, "seat_capacity", lambda: 7)
    monkeypatch.setattr(bracket, "active_count", lambda: 14)
    monkeypatch.setattr(S, "team_count", lambda scheduled=True: 14)
    return settings


# ── the format record itself ─────────────────────────────────────────────
def test_the_2027_format_is_data_on_the_edition_key():
    assert event_format.for_edition("philly-2027") is FMT
    assert event_format.for_edition("philly-2026") is event_format.DEFAULT
    assert FMT.slot_minutes == 75
    assert FMT.first_round.start == 19 * 60 + 30 and FMT.first_round.best_of == 3
    draft = [b for b in FMT.blocks if b.kind == "side"]
    assert [(b.day, b.start, b.end) for b in draft] == [(-1, 13 * 60, 17 * 60 + 30)]
    assert "unofficial" in draft[0].label


def test_the_group_day_ends_before_the_saturday_night_playin(ed):
    plan = S.slot_plan()
    sat = [r for r in S._timetable(plan=plan) if r[0] == 0 and r[3] == "round"]
    last_end = max(_min(t.split(" – ")[1]) for _o, t, _l, _k, _s in sat)
    assert last_end <= FMT.first_round.start


def test_a_format_falls_back_when_the_edition_has_no_friday():
    two_day = ics.Days("philly-2027", "x", "", SAT, SUN, ())
    assert event_format.fits(FMT, DAYS) and not event_format.fits(FMT, two_day)
    assert not event_format.fits(FMT, None)


# ── group rounds: count, days, slots ─────────────────────────────────────
def test_the_round_count_comes_from_the_format(ed, monkeypatch):
    assert S.group_rounds(14) == FMT.group_rounds
    assert len(S.active_schedule(14)) == FMT.group_rounds
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2026"))
    assert S.group_rounds(14) == 6 and len(S.active_schedule(14)) == 6


def test_the_formats_rounds_play_on_friday(ed):
    friday = {r for r, off in FMT.round_days if off == -1}
    assert friday, "the 2027 format puts group rounds on Friday"
    assert S.round_days() == {r: FRI for r in friday}
    assert all(S.round_day(r) == (FRI if r in friday else SAT) for r in range(1, S.group_rounds(14) + 1))


def test_friday_rounds_follow_the_edition_when_its_dates_move(ed, monkeypatch):
    later = ics.Days("philly-2027", "x", "", SAT + datetime.timedelta(7), SUN + datetime.timedelta(7),
                     (FRI + datetime.timedelta(7),))
    ed[S.round_days_key()] = json.dumps({"5": -1})
    monkeypatch.setattr(ics, "days", lambda: later)
    days = S.round_days()
    assert days[5] == FRI + datetime.timedelta(7)
    assert all(d == FRI + datetime.timedelta(7) for d in days.values())


def test_the_timetable_runs_seventy_five_minute_slots_across_two_days(ed):
    plan = S.slot_plan()
    days = S.timetable_days(plan)
    assert [d for d, _rows in days] == [FRI, SAT]
    rounds = [(d, t, lab) for d, rows in days for t, lab, k in rows if k == "round"]
    assert [lab for _d, _t, lab in rounds] == [f"Round {n}" for n in range(1, FMT.group_rounds + 1)]
    for _d, t, _lab in rounds:
        a, b = (_min(x) for x in t.split(" – "))
        assert b - a == 75
    starts = dict(FMT.day_starts)
    fri = [t for d, t, _l in rounds if d == FRI]
    sat = [t for d, t, _l in rounds if d == SAT]
    assert fri[0].startswith(_clock(starts[-1])) and sat[0].startswith(_clock(starts[0]))
    friday_rows = dict((lab, (t, k)) for t, lab, k in days[0][1])
    assert friday_rows["Draft tournament (unofficial)"] == ("1:00 PM – 5:30 PM", "side")
    saturday_rows = {lab: (t, k) for t, lab, k in days[1][1]}
    assert saturday_rows["Playoffs: Play-in (BO3)"] == ("7:30 PM – 10:30 PM", "playoff")


def test_round_times_label_each_round_by_its_own_slot(ed):
    plan = S.slot_plan()
    rt = S.round_times(plan=plan)
    starts = dict(FMT.day_starts)
    assert rt[1].startswith(_clock(starts[-1])) and rt[2].startswith(_clock(starts[-1] + 75))
    assert rt[3].startswith(_clock(starts[0]))


# ── the playoffs ─────────────────────────────────────────────────────────
def test_the_playin_is_best_of_three_on_saturday_night(ed):
    lay = bracket.active_layout()
    pi = [m for m in lay["matches"] if m["stage"] == "PI"]
    assert [(m["a"], m["b"]) for m in pi] == [
        ("seed:3", "seed:14"), ("seed:4", "seed:13"), ("seed:5", "seed:12"),
        ("seed:6", "seed:11"), ("seed:7", "seed:10"), ("seed:8", "seed:9")]
    assert all(m["best_of"] == 3 for m in pi)
    assert all(lay["times"][m["key"]] == "7:30 PM" and lay["days"][m["key"]] == -1 for m in pi)
    assert bracket.bye_count(14) == 2
    assert bracket.match_day("PI1", DAYS) == SAT and bracket.match_day("QF1", DAYS) == SUN


def test_sunday_runs_quarterfinals_to_final_on_the_ruled_clock(ed):
    lay = bracket.active_layout()
    t = lay["times"]
    assert {t[k] for k in ("QF1", "QF2", "QF3", "QF4")} == {"11:00 AM"}
    assert {t["SF1"], t["SF2"]} == {"2:30 PM"} and t["F"] == "6:30 PM"
    rows = bracket.sunday_timetable()
    assert ("6:30 PM – 9:30 PM", "Final (BO3)", "round") in rows
    assert not any(label.startswith("Play-in") for _t, label, _k in rows)
    by = {m["key"]: m for m in lay["matches"]}
    sunday = {k: (_min(v), _min(v) + 60 * by[k]["best_of"]) for k, v in t.items() if by[k]["stage"] != "PI"}
    for at in range(11 * 60, 22 * 60, 30):
        assert sum(1 for a, b in sunday.values() if a <= at < b) <= 7
    assert all(b <= sunday["F"][0] for k, (_a, b) in sunday.items() if k != "F")


def test_placement_runs_to_fourteenth(ed):
    places = [p for p, _src in bracket.active_layout()["placement"]]
    assert places == list(range(1, 15))


def test_the_default_format_keeps_a_sunday_best_of_one_playin(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2026"))
    lay = bracket.layout_for(14, 7)
    assert all(m["best_of"] == 1 for m in lay["matches"] if m["stage"] == "PI")
    assert "days" not in lay and bracket.eve_rows(14) == []


def test_a_playin_series_reports_as_best_of_three(ed, fake_db):
    fake_db.add("FROM lan_bracket WHERE mkey=%s AND edition=%s",
                {"team_a_id": 103, "team_b_id": 114, "score_a": None, "score_b": None,
                 "winner_team_id": None, "status": "pending"})
    with pytest.raises(ValueError, match="Best-of-3"):
        bracket.report_series("PI1", 3, 0)


# ── the team schedule and calendar ───────────────────────────────────────
@pytest.fixture
def published(ed, fake_db, monkeypatch):
    rounds = S.active_schedule(14)
    matches, mid = [], 0
    for rnd, pairs in enumerate(rounds, 1):
        for a, b in pairs:
            mid += 1
            ta, tb = TEAMS[a - 1], TEAMS[b - 1]
            matches.append({"id": mid, "round": rnd, "station": None, "map": None, "status": "final",
                            "team_a_id": ta["id"], "team_b_id": tb["id"], "score_a": 1, "score_b": 0,
                            "winner_team_id": ta["id"], "a_name": ta["name"], "a_tag": ta["tag"],
                            "a_seed": a, "b_name": tb["name"], "b_tag": tb["tag"], "b_seed": b})
    ed.update({"schedule_sat_published:philly-2027": "1", "schedule_sun_published:philly-2027": "1"})
    monkeypatch.setattr(seeding, "is_published", lambda flag: True)
    monkeypatch.setattr(S, "get_matches", lambda ed=None: matches)
    bracket_rows = [{"mkey": "PI1", "team_a_id": 103, "team_b_id": 114, "a_name": "Team 3",
                     "b_name": "Team 14", "a_tag": "T3", "b_tag": "T14", "source_a": "seed:3",
                     "source_b": "seed:14", "status": "pending", "station": None, "map": None,
                     "score_a": None, "score_b": None, "winner_team_id": None},
                    {"mkey": "QF1", "team_a_id": 101, "team_b_id": None, "a_name": "Team 1",
                     "b_name": None, "a_tag": "T1", "b_tag": None, "source_a": "seed:1",
                     "source_b": "W:PI6", "status": "pending", "station": None, "map": None,
                     "score_a": None, "score_b": None, "winner_team_id": None}]
    monkeypatch.setattr(bracket, "get_bracket", lambda ed=None: bracket_rows)
    return matches


def test_a_team_sees_friday_groups_and_the_saturday_night_playin(published):
    ts = team_matches.for_team(103)
    groups = ts["group"]
    friday = {r for r, off in FMT.round_days if off == -1}
    assert [g["day_name"] for g in groups] == ["Friday" if n in friday else "Saturday"
                                              for n in range(1, FMT.group_rounds + 1)]
    pi = ts["next"]
    assert pi["label"] == "Play-in 1" and pi["day_name"] == "Saturday"
    assert pi["time"] == "7:30 PM" and pi["best_of"] == 3
    assert ts["upcoming"] == []
    qf = team_matches.for_team(101)["next"]
    assert qf["label"] == "Quarterfinal 1" and qf["day_name"] == "Sunday" and qf["time"] == "11:00 AM"
    assert qf["pending"] == "Winner of Play-in 6"


def test_the_team_calendar_puts_the_playin_on_saturday(published):
    cal = ics.team_feed(103, "Team 3")
    assert re.search(rf"team103-sat-r1@wsdod-lan\r\nDTSTAMP:\d+T\d+Z\r\nDTSTART:{FRI:%Y%m%d}T1900", cal)
    assert re.search(rf"team103-Play-in 1@wsdod-lan\r\nDTSTAMP:\d+T\d+Z\r\nDTSTART:{SAT:%Y%m%d}T193000\r\n"
                     rf"DTEND:{SAT:%Y%m%d}T223000", cal)
    assert re.search(rf"team101-Quarterfinal 1@wsdod-lan\r\nDTSTAMP:\d+T\d+Z\r\nDTSTART:{SUN:%Y%m%d}T110000",
                     ics.team_feed(101, "Team 1"))


def test_the_overview_calendar_carries_the_draft_and_the_playin(published):
    cal = ics.schedule_feed()
    assert f"DTSTART:{FRI:%Y%m%d}T130000" in cal and "SUMMARY:Friday — Draft tournament (unofficial)" in cal
    assert f"DTSTART:{SAT:%Y%m%d}T193000" in cal and "SUMMARY:Saturday — Playoffs: Play-in (BO3)" in cal
    assert f"DTSTART:{FRI:%Y%m%d}T190000" in cal and "SUMMARY:Friday — Round 1 (group)" in cal


# ── staff move a round ───────────────────────────────────────────────────
@pytest.fixture
def staff(ed, fake_db, client, monkeypatch):
    real = fake_db.execute

    def execute(sql, params=None):
        if sql.startswith("INSERT INTO lan_settings"):
            ed[params[0]] = params[1]
        return real(sql, params)
    monkeypatch.setattr("app.db.execute", execute)
    monkeypatch.setattr(S, "edition", lambda: "philly-2027")
    monkeypatch.setattr(seeding, "edition", lambda: "philly-2027")
    (fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "staff"}])
     .add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
     .add("FROM lan_settings", None))
    sign_in(client, STAFF)
    return client


def test_staff_move_a_friday_round_to_saturday_and_back(ed, staff):
    friday = sorted(r for r, off in FMT.round_days if off == -1)
    rnd = friday[0]
    staff.post("/admin/schedule/round-day", data={"round": str(rnd), "day": SAT.isoformat()},
               follow_redirects=False)
    assert json.loads(ed[S.round_days_key()]) == {str(rnd): {"off": 0, "wd": SAT.weekday()}}
    assert rnd not in S.round_days()
    staff.post("/admin/schedule/round-day", data={"round": str(rnd), "day": ""},
               follow_redirects=False)
    assert json.loads(ed[S.round_days_key()]) == {}
    assert S.round_days()[rnd] == FRI


def test_a_staff_pick_is_kept_as_its_weekday_and_offset(ed, staff):
    staff.post("/admin/schedule/round-day", data={"round": "6", "day": FRI.isoformat()},
               follow_redirects=False)
    assert json.loads(ed[S.round_days_key()]) == {"6": {"off": -1, "wd": FRI.weekday()}}
    assert S.round_days()[6] == FRI


THU = FRI - datetime.timedelta(1)


@pytest.mark.parametrize("stored", [{"off": -1, "wd": 4}, "2027-07-16"])
def test_a_friday_pick_stays_on_friday_when_the_event_grows_a_thursday(ed, monkeypatch, stored):
    """Thursday to Sunday: the day before the group day is still Friday, but the
    first day is Thursday. The pick keeps its weekday rather than its position."""
    assert FRI.weekday() == 4
    ed[S.round_days_key()] = json.dumps({"6": stored})
    monkeypatch.setattr(ics, "days", lambda: ics.Days("philly-2027", "x", "", SAT, SUN, (THU, FRI)))
    assert S.round_days()[6] == FRI
    assert S.stranded_round_days() == []


def test_a_friday_pick_keeps_its_weekday_when_the_dates_shift_a_day(ed, monkeypatch):
    """Friday to Monday: the group day is now Sunday, so the old offset (-1) would
    land on Saturday. The weekday wins while the event still has a Friday."""
    sat, sun, mon = SAT, SUN, SUN + datetime.timedelta(1)
    ed[S.round_days_key()] = json.dumps({"6": {"off": -1, "wd": 4}})
    monkeypatch.setattr(ics, "days", lambda: ics.Days("philly-2027", "x", "", sun, mon, (FRI, sat)))
    assert S.round_days()[6] == FRI


def test_an_older_iso_pick_follows_its_weekday_to_the_new_dates(ed, monkeypatch):
    later = ics.Days("philly-2027", "x", "", SAT + datetime.timedelta(7), SUN + datetime.timedelta(7),
                     (FRI + datetime.timedelta(7),))
    ed[S.round_days_key()] = json.dumps({"6": FRI.isoformat()})
    monkeypatch.setattr(ics, "days", lambda: later)
    assert S.round_days()[6] == FRI + datetime.timedelta(7)


def test_a_pick_whose_day_is_gone_is_flagged_on_the_schedule_page(ed, staff, monkeypatch):
    """Saturday and Sunday only: Friday is gone, so the round plays on the group
    day, and staff are told instead of finding it moved."""
    ed[S.round_days_key()] = json.dumps({"6": {"off": -1, "wd": 4}})
    monkeypatch.setattr(ics, "days", lambda: ics.Days("philly-2027", "x", "", SAT, SUN, ()))
    assert 6 not in S.round_days()
    assert S.stranded_round_days() == [6]
    page = staff.get("/schedule").text
    assert "Round 6 was set to a day the event" in page


def test_no_stranded_warning_while_every_pick_has_its_day(ed, staff):
    ed[S.round_days_key()] = json.dumps({"6": {"off": -1, "wd": 4}})
    assert S.stranded_round_days() == []
    assert "set to a day the event" not in staff.get("/schedule").text


# ── draws at seven rounds ────────────────────────────────────────────────
@pytest.mark.parametrize("key,variance,lo,hi,top4", [
    ("locked", None, None, None, None),
    ("balanced", 1.68, 50, 54, 6),
    ("fairest", 0.25, 52, 53, 4),
])
def test_the_seven_round_draws_are_legal(key, variance, lo, hi, top4):
    rounds = S.DRAW_OPTIONS_BY_ROUNDS[7][14][key]
    assert len(rounds) == 7 and all(len(r) == 7 for r in rounds)
    assert all(sorted(x for p in r for x in p) == list(range(1, 15)) for r in rounds)
    pairs = [tuple(sorted(p)) for r in rounds for p in r]
    assert len(pairs) == len(set(pairs))
    assert not any(a <= 4 and b <= 4 for r in rounds[:3] for a, b in r)
    assert (1, 2) in [tuple(sorted(p)) for p in rounds[-1]]
    st = S._draw_stats(rounds, 14)
    if variance is not None:
        assert round(st["variance"], 2) == variance
        assert (st["min"], st["max"], st["top4_clashes"]) == (lo, hi, top4)


def test_seven_rounds_offer_the_three_draws_and_keep_their_own_setting(ed):
    assert set(S.draw_options(14)) == {"locked", "balanced", "fairest"}
    assert S.draw_setting(14) == "active_draw_14_r7"
    assert S.active_schedule(14) == S.DRAW_OPTIONS_BY_ROUNDS[7][14][S.default_draw(14)]
    ed["active_draw_14_r7"] = "balanced"
    assert S.active_schedule(14) == S.SCHEDULE_14_R7_BALANCED
    assert S.even_slates_possible(14) is False


# ── seats ────────────────────────────────────────────────────────────────
def test_the_seat_fallback_is_ninety_and_staff_terms_win(monkeypatch):
    assert stations.VENUE_PCS == 90 and stations.match_capacity() == 7
    from app import registration

    class T:
        seats = 120
    monkeypatch.setattr(registration, "terms", lambda: T)
    assert stations.venue_pcs() == 120
    T.seats = 0
    assert stations.venue_pcs() == 90


# ── map-skip vote ────────────────────────────────────────────────────────
def test_with_as_many_rounds_as_maps_there_is_no_skip(ed, fake_db, client, monkeypatch):
    from app import mapskip
    from app.routes import mappoll_routes
    monkeypatch.setattr(mappoll_routes, "_group_rounds", lambda: 7)
    monkeypatch.setattr(mapskip, "pool_maps", lambda: [f"dod_m{i}" for i in range(7)])
    monkeypatch.setattr(mapskip, "poll_is_open", lambda: True)
    monkeypatch.setattr(mapskip, "get_all_ballots", lambda: {})
    monkeypatch.setattr(mappoll_routes, "_teams_by_id", lambda: {})
    monkeypatch.setattr(seeding, "is_published", lambda flag: False)
    page = client.get("/mapskip").text
    assert 'id="no-skip"' in page and "every map is played" in page


# ── the 2027 defaults as ruled, and staff changing them ──────────────────
FAIREST_7 = [
    [(1, 7), (2, 6), (3, 9), (4, 5), (8, 14), (10, 13), (11, 12)],
    [(1, 9), (2, 10), (3, 11), (4, 12), (5, 8), (6, 14), (7, 13)],
    [(1, 11), (2, 13), (3, 5), (4, 10), (6, 8), (7, 12), (9, 14)],
    [(1, 3), (2, 4), (5, 9), (6, 7), (8, 13), (10, 12), (11, 14)],
    [(1, 8), (2, 11), (3, 4), (5, 6), (7, 10), (9, 13), (12, 14)],
    [(1, 12), (2, 7), (3, 14), (4, 6), (5, 13), (8, 11), (9, 10)],
    [(1, 2), (3, 8), (4, 14), (5, 10), (6, 12), (7, 9), (11, 13)],
]


def test_the_default_2027_draw_is_fairest_7_with_no_group_rematch(ed):
    assert S.active_draw_key(14) == "fairest"
    rounds = S.active_schedule(14)
    assert rounds == FAIREST_7
    opp = {s: [] for s in range(1, 15)}
    for rnd in rounds:
        for a, b in rnd:
            opp[a].append(b)
            opp[b].append(a)
    assert all(len(o) == 7 and len(set(o)) == 7 for o in opp.values())
    assert {sum(o) for o in opp.values()} == {52, 53}


def test_the_2027_default_timetable(ed):
    days = S.timetable_days(S.slot_plan())
    assert days == [
        (FRI, [("1:00 PM – 5:30 PM", "Draft tournament (unofficial)", "side"),
                    ("6:30 PM – 7:00 PM", "Player Check In / Setup", "setup"),
                    ("7:00 PM – 8:15 PM", "Round 1", "round"),
                    ("8:15 PM – 9:30 PM", "Round 2", "round")]),
        (SAT, [("11:30 AM – 12:00 PM", "Player Check In / Setup", "setup"),
                      ("12:00 PM – 1:15 PM", "Round 3", "round"),
                      ("1:15 PM – 2:30 PM", "Round 4", "round"),
                      ("2:30 PM – 3:45 PM", "Round 5", "round"),
                      ("3:45 PM – 5:00 PM", "Round 6", "round"),
                      ("5:00 PM – 6:15 PM", "Round 7", "round"),
                      ("6:15 PM – 7:30 PM", "Dinner", "break"),
                      ("7:30 PM – 10:30 PM", "Playoffs: Play-in (BO3)", "playoff")]),
    ]


def test_staff_change_rounds_slot_and_a_days_start(ed, staff, monkeypatch):
    monkeypatch.setattr(S, "matches_exist", lambda: False)
    r = staff.post("/admin/schedule/format", follow_redirects=False,
                   data={"group_rounds": "6", "slot_minutes": "60", "start_-1": "18:00", "start_0": ""})
    assert r.status_code == 303
    assert json.loads(ed[KEY]) == {"group_rounds": 6, "slot_minutes": 60,
                                                    "day_starts": {"-1": 18 * 60}}
    assert S.group_rounds(14) == 6 and len(S.active_schedule(14)) == 6
    assert S.draw_setting(14) == "active_draw_14"
    rt = S.round_times(plan=S.slot_plan())
    assert rt[1] == "6:00 PM – 7:00 PM" and rt[3] == "12:00 PM – 1:00 PM"
    staff.post("/admin/schedule/format", follow_redirects=False,
               data={"group_rounds": "7", "slot_minutes": "75", "start_-1": "", "start_0": ""})
    assert json.loads(ed[KEY]) == {}
    assert event_format.for_edition() == FMT


def test_the_round_count_holds_once_matches_are_generated(ed, staff, monkeypatch):
    monkeypatch.setattr(S, "matches_exist", lambda: True)
    staff.post("/admin/schedule/format", follow_redirects=False,
               data={"group_rounds": "6", "slot_minutes": "75"})
    assert KEY not in ed and S.group_rounds(14) == 7


def test_a_bad_format_value_is_refused(ed, staff):
    staff.post("/admin/schedule/format", follow_redirects=False,
               data={"group_rounds": "7", "slot_minutes": "70"})
    staff.post("/admin/schedule/format", follow_redirects=False,
               data={"group_rounds": "99", "slot_minutes": "75"})
    assert KEY not in ed


def test_a_malformed_stored_format_reads_as_the_default(ed):
    ed[KEY] = json.dumps({"group_rounds": "seven", "slot_minutes": 7,
                                           "day_starts": {"x": 1, "0": -5}})
    assert event_format.for_edition() == FMT
    ed[KEY] = "not json"
    assert event_format.for_edition() == FMT


def test_only_staff_change_the_format(ed, fake_db, client):
    fake_db.add("FROM lan_admins ORDER BY added_at", []).add("FROM lan_players p JOIN lan_teams t", None)
    r = client.post("/admin/schedule/format", data={"group_rounds": "6", "slot_minutes": "60"},
                    follow_redirects=False)
    assert r.status_code in (302, 303, 401, 403) and KEY not in ed


def test_the_schedule_page_shows_both_days_and_the_staff_format_form(ed, staff, fake_db, monkeypatch):
    monkeypatch.setattr(S, "get_matches", lambda ed=None: [])
    monkeypatch.setattr(S, "seed_map", lambda scheduled=True: {})
    fake_db.add("FROM lan_teams", []).add("FROM lan_schedule", []).add("FROM lan_bracket", [])
    page = staff.get("/schedule").text
    assert 'id="sched-format"' in page and 'name="start_-1"' in page and 'value="19:00"' in page
    assert '<h4><time datetime="2027-07-16">Friday 16 July</time></h4>' in page
    assert '<h4><time datetime="2027-07-17">Saturday 17 July</time></h4>' in page
    assert "Draft tournament (unofficial)" in page and "not part of the team competition" in page
    assert "Round 1, Friday" in page and "seven rounds" in page


def test_the_bracket_page_says_the_playin_is_best_of_three_on_saturday(ed, staff, fake_db, monkeypatch):
    monkeypatch.setattr(S, "get_matches", lambda ed=None: [])
    monkeypatch.setattr(bracket, "get_bracket", lambda ed=None: [])
    fake_db.add("FROM lan_teams", []).add("FROM lan_schedule", []).add("FROM lan_bracket", [])
    page = " ".join(staff.get("/bracket").text.split())
    assert "Best of 3" in page and "Saturday 7:30 PM" in page
    assert "The Play-in is best-of-three, played Saturday 7:30 PM" in page
