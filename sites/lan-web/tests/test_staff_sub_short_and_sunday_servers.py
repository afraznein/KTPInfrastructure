"""Staff can add a substitute, a short roster is marked where staff, its captain
and the public look, Sunday's plan never books more matches than the edition
has servers, and the staff registration page names the database's clock."""
import re
from datetime import datetime

import pytest

from app import admin_registration_view as view
from app import bracket as B
from app import db, paid, stations
from app.routes import admin_routes, registration_routes
from test_team_registration import ADMIN, CAPTAIN, cfg, post, register, sdb, sign_in  # noqa: F401


@pytest.fixture
def lone_team(client, sdb, cfg, monkeypatch):  # noqa: F811
    """A registered team with only its captain: short under the default minimum of 6."""
    monkeypatch.setattr(paid, "settings", registration_routes.settings)
    monkeypatch.setattr(admin_routes, "settings", registration_routes.settings)
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    return sdb.one("SELECT id FROM lan_teams")["id"]


@pytest.fixture
def staff(client, lone_team):
    sign_in(client, ADMIN, "staff")
    return client


def add(c, team, name, steam, **extra):
    return post(c, "/admin/player/add", team_id=str(team), display_name=name, steam_id=steam, **extra)


# ── the staff add-player form can mark a substitute ───────────────────────
def test_staff_add_can_mark_a_substitute_and_logs_it(staff, sdb, lone_team):
    assert add(staff, lone_team, "benchwarmer", "STEAM_0:1:5150", is_sub="1").status_code == 303
    row = sdb.one("SELECT is_sub, is_captain FROM lan_players WHERE display_name='benchwarmer'")
    assert (row["is_sub"], row["is_captain"]) == (1, 0)
    note = sdb.one("SELECT new_value FROM lan_admin_audit WHERE action='player_add'")["new_value"]
    assert note.endswith("(sub)")


def test_staff_add_without_the_box_is_a_player(staff, sdb, lone_team):
    # control: the mark comes from the box, not from the route
    assert add(staff, lone_team, "starter", "STEAM_0:1:5151").status_code == 303
    assert sdb.one("SELECT is_sub FROM lan_players WHERE display_name='starter'")["is_sub"] == 0


def test_a_captain_cannot_also_be_a_substitute(staff, sdb, lone_team):
    before = sdb.count("lan_players")
    r = add(staff, lone_team, "both", "STEAM_0:1:5152", is_sub="1", is_captain="1")
    assert r.status_code == 400 and sdb.count("lan_players") == before


def test_the_staff_form_offers_the_box():
    from pathlib import Path
    tpl = (Path(__file__).resolve().parents[1] / "app" / "templates" / "admin_rosters.html").read_text(encoding="utf-8")
    form = re.search(r"<form[^>]*admin_player_add.*?</form>", tpl, re.S).group(0)
    assert 'name="is_sub"' in form and 'name="is_captain"' in form
    assert "{% elif p.is_sub %}<strong>SUB</strong>" in tpl


# ── the short badge ────────────────────────────────────────────────────────
def _badge(page):
    return (re.search(r'class="short-badge[^"]*"[^>]*>short \((\d+) of (\d+)\)', page)
            or re.search(r'class="short-badge[^"]*"[^>]*>(\d+) of \d+ players, short of (\d+)', page))


def test_the_captain_sees_the_team_is_short(client, lone_team):
    m = _badge(client.get("/register").text)
    assert m and m.groups() == ("1", "6")


def test_the_team_page_shows_it_short(client, lone_team):
    # In khaki, as a count: short of six before seeding is normal, not an error.
    m = re.search(r'class="team-count">(\d+) of (\d+) players<', client.get(f"/team/{lone_team}").text)
    assert m and m.groups() == ("1", "6")


def test_staff_registration_marks_the_short_team(staff):
    m = _badge(staff.get("/admin/registration").text)
    assert m and m.groups() == ("1", "6")


def test_no_badge_once_the_minimum_is_met(staff, cfg, monkeypatch):
    # control: the badge follows the minimum rather than always showing
    cfg(min_roster=1)
    monkeypatch.setattr(paid, "settings", registration_routes.settings)
    page = staff.get("/admin/registration").text
    assert "Waiting for approval (1)" in page and _badge(page) is None


# ── the database's clock on the staff registration page ──────────────────
def test_the_db_clock_names_the_session_zone(monkeypatch):
    monkeypatch.setattr(db, "query_one", lambda sql, p=None: {"tz": "SYSTEM", "sys": "EST", "off": -300})
    assert view.db_clock() == "the server's zone (EST), UTC-5:00 at the moment"
    monkeypatch.setattr(db, "query_one", lambda sql, p=None: {"tz": "+00:00", "sys": "UTC", "off": 0})
    assert view.db_clock() == "+00:00, UTC+0:00 at the moment"


def test_an_unreadable_db_clock_says_so_instead_of_failing(staff):
    # SQLite cannot answer @@session.time_zone, so this is the unreadable path.
    page = staff.get("/admin/registration").text
    assert "whose zone could not be read just now" in page


def test_the_page_carries_the_zone_when_the_db_names_it(staff, monkeypatch):
    monkeypatch.setattr(view, "db_clock", lambda: "the server's zone (EDT), UTC-4:00 at the moment")
    page = staff.get("/admin/registration").text
    assert "zone (EDT), UTC-4:00 at the moment." in page and "whose zone could not be read" not in page


# ── Sunday is held to the edition's servers ───────────────────────────────
def _minutes(clock):
    t = datetime.strptime(clock.strip(), "%I:%M %p")
    return t.hour * 60 + t.minute


def _peak(lay):
    best = {m["key"]: m["best_of"] for m in lay["matches"]}
    spans = [(_minutes(t), _minutes(t) + 60 * best[k]) for k, t in lay["times"].items()]
    return max(sum(1 for s, e in spans if s <= at < e) for at, _ in spans)


# Fields that finish before midnight; bigger fields on few servers run past it.
@pytest.mark.parametrize("n", [6, 9, 12, 13])
@pytest.mark.parametrize("servers", [3, 5])
def test_no_sunday_hour_books_more_matches_than_servers(n, servers):
    lay = B.layout_for(n, servers)
    assert _peak(lay) <= servers
    by = {m["key"]: m for m in lay["matches"]}
    for k, t in lay["times"].items():
        for src in (by[k]["a"], by[k]["b"]):
            if not src.startswith("seed:"):
                f = src.split(":")[1]
                assert _minutes(lay["times"][f]) + 60 * by[f]["best_of"] <= _minutes(t) or \
                    _minutes(t) < _minutes(lay["times"][f]), f"{k} starts before {f} ends"


def test_a_twelve_team_field_on_five_servers_leaves_the_2026_clock():
    """The hand-built 12 runs six at once; five servers cannot play it."""
    assert B.peak_matches(B.LAYOUTS[12]) == 6
    assert B.layout_for(12, 5) is not B.LAYOUTS[12]
    assert B.peak_matches(B.layout_for(12, 5)) == 5
    assert not B.hand_times(12, 5) and B.sunday_timetable(12, 5) is not B.SUNDAY_TIMETABLE
    assert [m["key"] for m in B.layout_for(12, 5)["matches"]] == [m["key"] for m in B.LAYOUTS[12]["matches"]]


def test_the_2026_clock_stands_where_the_servers_cover_it():
    # control: a hand layout that fits keeps its published times untouched
    assert B.layout_for(10, 5) is B.LAYOUTS[10] and B.hand_times(10, 5)
    assert B.layout_for(12) is B.LAYOUTS[12] and B.layout_for(12, 9) is B.LAYOUTS[12]


def test_a_wide_round_plays_in_waves_and_the_next_waits():
    lay = B.layout_for(16, 5)
    r16 = [m["key"] for m in lay["matches"] if m["stage"] == "R16"]
    starts = sorted({_minutes(lay["times"][k]) for k in r16})
    assert len(r16) == 8 and len(starts) == 2
    last_end = max(_minutes(lay["times"][k]) + 180 for k in r16)
    assert all(_minutes(lay["times"][k]) >= last_end
               for k in (m["key"] for m in lay["matches"] if m["stage"] == "QF"))


def test_the_live_bracket_reads_the_editions_servers(monkeypatch):
    monkeypatch.setattr(B, "active_count", lambda: 12)
    monkeypatch.setattr(stations, "server_count", lambda: 5)
    assert B.peak_matches(B.active_layout()) == 5
    assert B.sunday_timetable() == B.layout_for(12, 5)["timetable"]
    monkeypatch.setattr(stations, "server_count", lambda: None)
    assert B.active_layout() is B.LAYOUTS[12]
