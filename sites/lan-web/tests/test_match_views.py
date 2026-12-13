"""What a rostered player sees of their own next match, and the live boards
that hold still while someone types.

The next-match block follows the same publish gates as /schedule and /bracket,
so it never names a pairing staff have not released. Ids here are synthetic."""
import re
from pathlib import Path

import pytest

from app import bracket, next_match
from app.config import settings
from app import schedule as sched
from conftest import sign_in

CAPTAIN, PLAYER, STRANGER = 486227681885683721, 486227681885683722, 486227681885683723
TEAMS = [{"id": 100 + s, "name": f"Team {s}", "tag": f"T{s}", "seed": s} for s in range(1, 11)]
STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
TEMPLATES = STATIC.parent / "templates"


def _row(mid, rnd, a, b, status="scheduled", station=None, mapname=None):
    ta, tb = TEAMS[a - 1], TEAMS[b - 1]
    return {"id": mid, "round": rnd, "station": station, "map": mapname, "status": status,
            "team_a_id": ta["id"], "team_b_id": tb["id"], "score_a": None, "score_b": None,
            "winner_team_id": None, "a_name": ta["name"], "a_tag": ta["tag"], "a_seed": ta["seed"],
            "b_name": tb["name"], "b_tag": tb["tag"], "b_seed": tb["seed"]}


@pytest.fixture
def event(fake_db):
    """Ten teams, a drawn group schedule, and Team 1's captain and player rostered."""
    fake_db.published = {"schedule_sat_published"}
    fake_db.matches = [_row(1, 1, 1, 2, status="final", station=1, mapname="dod_anzio"),
                       _row(2, 1, 3, 4),
                       _row(7, 2, 5, 1, station=4, mapname="dod_flash"),
                       _row(9, 3, 1, 6)]
    fake_db.bracket = []
    fake_db.locked = False

    def ident(p):
        did = p[0] if p else None
        if did not in (CAPTAIN, PLAYER):
            return None
        return {"player_id": 1 if did == CAPTAIN else 2, "discord_id": did, "discord_name": "x",
                "display_name": "cap" if did == CAPTAIN else "rifle", "steam_id": None,
                "is_captain": int(did == CAPTAIN), "team_id": 101, "team_name": "Team 1",
                "team_tag": "T1", "seed": 1, "registered_by": did, "approved_at": "2027-01-01"}

    def setting(p):
        key = p[0] if p else ""
        return {"v": "1"} if key.split(":")[0] in fake_db.published else None

    (fake_db
     .add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", ident)
     .add("SELECT * FROM lan_teams WHERE id=%s", lambda p: next(
         ({**t, "approved_at": "2027-01-01", "registered_by": 1} for t in TEAMS if t["id"] == p[0]), None))
     .add("FROM lan_players WHERE team_id=%s", [])
     .add("FROM lan_demos", [])
     .add("FROM lan_admins ORDER BY added_at", [])
     .add("SELECT v FROM lan_settings", setting)
     .add("COUNT(*) AS c FROM lan_teams", {"c": 10})
     .add("COUNT(*) AS n FROM lan_teams", {"n": 10})
     .add("WHERE seed IS NOT NULL", TEAMS)
     .add("FROM lan_schedule m", lambda p: fake_db.matches)
     .add("FROM lan_bracket WHERE edition=%s LIMIT 1", lambda p: {"x": 1} if fake_db.locked else None)
     .add("FROM lan_bracket", lambda p: fake_db.bracket)
     .add("FROM lan_teams", TEAMS)
     .add("FROM lan_schedule", [])
     .add("FROM lan_settings", None))
    return fake_db


def _ident(did):
    return {"team_id": 101, "is_captain": int(did == CAPTAIN)}


# ── the block's content ───────────────────────────────────────────────────
def test_the_next_match_is_the_first_unplayed_one(event):
    nm = next_match.for_ident(_ident(PLAYER))
    assert nm["stage"] == "Group stage" and nm["label"] == "Round 2"
    assert nm["opponent"] == "Team 5" and nm["server"] == 4 and nm["map"] == "dod_flash"
    assert nm["anchor"] == "match-7" and nm["page"] == "schedule"
    assert nm["time"]
    assert nm["report"] is False


def test_a_captain_is_offered_the_report_until_results_lock(event):
    assert next_match.for_ident(_ident(CAPTAIN))["report"] is True
    event.locked = True
    assert next_match.for_ident(_ident(CAPTAIN))["report"] is False


def test_an_unpublished_schedule_names_no_opponent(event):
    event.published = set()
    assert next_match.for_ident(_ident(PLAYER)) is None
    assert next_match.for_ident(_ident(PLAYER), staff=True)["opponent"] == "Team 5"


def test_nothing_without_a_roster_row_or_a_draw(event):
    assert next_match.for_ident(None) is None
    assert next_match.for_ident({"team_id": None}) is None
    assert next_match.for_ident(_ident(PLAYER), drawn=False) is None


def test_after_the_groups_it_is_the_first_unplayed_series(event, monkeypatch):
    for m in event.matches:
        m["status"] = "final"
    event.published.add("schedule_sun_published")
    event.bracket = [
        {"mkey": "QF1", "team_a_id": 101, "team_b_id": 108, "a_name": "Team 1", "b_name": "Team 8",
         "status": "final", "station": 1, "map": None},
        {"mkey": "SF1", "team_a_id": 101, "team_b_id": None, "a_name": "Team 1", "b_name": None,
         "status": "scheduled", "station": 2, "map": None},
    ]
    monkeypatch.setattr(bracket, "get_bracket", lambda ed=None: event.bracket)
    monkeypatch.setattr(bracket, "active_by_key", lambda: {"SF1": {"label": "Semi-final 1"}})
    monkeypatch.setattr(bracket, "match_time", lambda mkey: "3:00 PM")
    nm = next_match.for_ident(_ident(CAPTAIN))
    assert nm["stage"] == "Playoffs" and nm["label"] == "Semi-final 1"
    # The other side is still being played for: no name, no veto, no report.
    assert nm["opponent"] is None and nm["veto"] is None and nm["report"] is False
    assert nm["anchor"] == "bkt-SF1" and nm["time"].startswith("3:00 PM")
    event.bracket[1].update(team_b_id=104, b_name="Team 4")
    nm = next_match.for_ident(_ident(CAPTAIN))
    assert nm["opponent"] == "Team 4" and nm["veto"] == "SF1" and nm["report"] is True


def test_a_failing_read_hides_the_block_instead_of_the_page(event, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("db away")
    monkeypatch.setattr(sched, "get_matches", broken)
    assert next_match.for_ident(_ident(PLAYER)) is None


# ── the block on the pages ────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/schedule", "/me", "/team/101"])
def test_a_rostered_player_sees_their_next_match(client, event, path):
    sign_in(client, PLAYER)
    page = client.get(path)
    assert page.status_code == 200, page.text[:300]
    assert "Your next match" in page.text and "Team 5" in page.text


@pytest.mark.parametrize("who", [None, STRANGER])
def test_no_block_for_someone_on_no_roster(client, event, who):
    if who:
        sign_in(client, who)
    assert "Your next match" not in client.get("/schedule").text


def test_another_teams_page_carries_no_block(client, event):
    sign_in(client, PLAYER)
    assert "Your next match" not in client.get("/team/105").text


def test_the_report_link_lands_on_the_match_row(client, event):
    sign_in(client, CAPTAIN)
    page = client.get("/schedule").text
    assert 'id="match-7"' in page
    assert re.search(r'href="[^"]*/schedule#match-7"[^>]*>Report the score', page)


# ── a live board holds still while someone types ────────────────────────
def test_the_board_reloads_by_script_not_a_meta_refresh(client, event):
    page = client.get("/schedule").text
    assert 'data-refresh="60"' in page and "live_refresh.js" in page
    # Only the no-script fallback may carry a meta refresh.
    for tag in re.findall(r'<meta http-equiv="refresh"[^>]*>', page):
        assert page[:page.index(tag)].rstrip().endswith("<noscript>")


def test_a_captain_owing_a_score_gets_no_scriptless_reload(client, event):
    sign_in(client, CAPTAIN)
    page = client.get("/schedule").text
    assert 'http-equiv="refresh"' not in page and 'data-refresh="60"' in page


def test_staff_boards_never_reload(client, event):
    from app import auth
    event.rules.insert(0, ("FROM lan_admins ORDER BY added_at",
                           [{"discord_id": STRANGER, "label": "staff"}]))
    sign_in(client, STRANGER)
    assert auth  # staff reach the page through the same session path
    page = client.get("/schedule").text
    assert "data-refresh" not in page and 'http-equiv="refresh"' not in page


def test_the_reload_script_waits_while_a_field_is_focused_or_edited():
    js = (STATIC / "live_refresh.js").read_text(encoding="utf-8")
    assert "document.activeElement" in js and "defaultValue" in js
    assert "defaultChecked" in js and "defaultSelected" in js
    assert "setTimeout(tick, retry)" in js


# ── the team page ────────────────────────────────────────────────────────
@pytest.fixture
def roster(event):
    event.players = [
        {"display_name": "cap", "is_captain": 1, "is_sub": 0, "checked_in_at": "2027-06-12 09:00:00"},
        {"display_name": "rifle", "is_captain": 0, "is_sub": 0, "checked_in_at": None},
        {"display_name": "bench", "is_captain": 0, "is_sub": 1, "checked_in_at": None},
    ]
    event.rules.insert(0, ("FROM lan_players WHERE team_id=%s", lambda p: event.players))
    return event


def test_the_team_page_marks_the_substitute(client, roster):
    page = client.get("/team/101").text
    assert re.search(r'bench\s*<span class="team-role">sub</span>', page)
    assert page.count('<span class="team-role">sub</span>') == 1


def test_check_in_marks_show_only_while_check_in_is_open(client, roster, monkeypatch):
    from app.routes import checkin_routes
    page = client.get("/team/101").text
    assert "checked in</span>" not in page
    monkeypatch.setattr(checkin_routes, "is_open", lambda: True)
    page = client.get("/team/101").text
    assert page.count('class="tm-in">checked in') == 1
    assert page.count('class="tm-out">not checked in') == 2


def test_the_team_page_links_its_reports_and_demos(client, roster, monkeypatch):
    from app import demos, match_reports
    monkeypatch.setattr(match_reports, "listing", lambda staff, published: [
        {"edition": settings.edition, "match_key": "g-7", "team_a": "Team 5",
         "team_b": "Team 1", "map_name": "dod_flash"},
        {"edition": settings.edition, "match_key": "g-2", "team_a": "Team 3",
         "team_b": "Team 4", "map_name": "dod_anzio"},
    ])
    monkeypatch.setattr(demos, "listing", lambda team_id=None, *a, **k: [{"id": 1}, {"id": 2}])
    page = client.get("/team/101").text
    assert "Team 5 v Team 1" in page and "Team 3 v Team 4" not in page
    assert re.search(r'href="[^"]*/demos\?team=101"[^>]*>2 demos', page)


# ── the bracket on a phone ───────────────────────────────────────────────
@pytest.fixture
def playoffs(fake_db):
    from test_any_field_pages import _field
    return _field(fake_db, 10)


def test_the_bracket_has_a_list_by_round_for_phones(client, playoffs):
    page = client.get("/bracket").text
    lay = bracket.layout_for(10)
    assert '<section class="bkt-list"' in page
    assert page.count('<li class="bkt-li">') == len(lay["matches"])
    # The trees sit behind a no-script toggle on a phone, after the list.
    toggle = page.index('<input type="checkbox" id="bkt-show" class="bkt-show" data-view>')
    assert page.index('<section class="bkt-list"') < toggle < page.index('<div class="bkt-trees">')
    assert "Show the bracket" in page
    assert page.index("Championship bracket") > page.index('<div class="bkt-trees">')
    assert page.index('<div class="bkt-trees">') < page.index("Placement bracket")
    assert "pages.css" in page
    sheet = (Path(__file__).resolve().parents[1] / "app" / "static" / "pages.css").read_text(encoding="utf-8")
    css = re.search(r"@media \(max-width: 700px\) \{([^@]*?\.bkt-trees[^@]*?)\}\s*\}", sheet, re.S).group(1)
    assert ".bkt-list { display:block; }" in css
    assert ".bkt-trees { display:none; }" in css
    assert ".bkt-show:checked ~ .bkt-trees { display:block; }" in sheet


def test_the_playoff_rules_fold_away(client, playoffs):
    page = client.get("/bracket").text
    assert '<details class="bkt-how" id="bkt-how" data-view>' in page and "How the playoffs work" in page


def test_a_bracket_score_box_says_whose_score_it_is(client, playoffs, monkeypatch):
    from app import auth
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    slots = [{"mkey": m["key"], "team_a_id": 101, "team_b_id": 102, "a_name": "Team 1",
              "b_name": "Team 2", "status": "scheduled", "score_a": None, "score_b": None,
              "winner_team_id": None, "station": None, "forfeit": None, "map": None}
             for m in bracket.layout_for(10)["matches"][:1]]
    playoffs.rules.insert(0, ("FROM lan_bracket", slots))
    page = client.get("/bracket").text
    assert 'aria-label="Team 1 maps won"' in page and 'aria-label="Team 2 maps won"' in page
    assert re.search(r'<span class="bkt-name"><a href="[^"]*/team/101">Team 1</a>', page)


@pytest.mark.parametrize("n", [4, 7, 13, 16, 20, 24])
def test_the_phone_list_holds_every_series_once_for_any_field(client, fake_db, n):
    from test_any_field_pages import _field
    _field(fake_db, n)
    page = client.get("/bracket").text
    assert page.count('<li class="bkt-li">') == len(bracket.layout_for(n)["matches"])


def test_team_and_schedule_offer_a_calendar_subscription(client, roster, monkeypatch):
    from app import ics
    import datetime
    dated = ics.Days("philly-2027", "Philly 2027", "", datetime.date(2027, 6, 12),
                     datetime.date(2027, 6, 13), ())
    monkeypatch.setattr(ics, "days", lambda: dated)  # the edition's dates are recorded
    page = client.get("/team/101").text
    assert 'href="webcal://testserver/team/101.ics">Subscribe to matches</a>' in page
    assert 'href="http://testserver/team/101.ics">or download the file</a>' in page
    page = client.get("/schedule").text
    assert 'href="webcal://testserver/schedule.ics">Subscribe to the schedule</a>' in page


def test_no_calendar_is_offered_before_the_dates_are_set(client, roster, monkeypatch):
    """The feeds 404 until the edition has dates, so the pages must not link them."""
    from app import ics
    monkeypatch.setattr(ics, "days", lambda: None)
    assert client.get("/schedule.ics").status_code == 404           # control: the feed is absent
    for path in ("/team/101", "/schedule"):
        page = client.get(path).text
        assert ".ics" not in page and "Subscribe to" not in page, path
    assert "Group stage" in client.get("/schedule").text              # control: the page rendered

# ── the block on the static home, through /api/session ────────────────────
def test_the_session_carries_the_next_match_for_the_static_home(client, event):
    sign_in(client, CAPTAIN)
    nm = client.get("/api/session").json()["next_match"]
    assert nm["opponent"] == "Team 5" and nm["label"] == "Round 2"
    assert nm["server"] == 4 and nm["map"] == "dod_flash"
    assert nm["url"] == "/schedule#match-7" and nm["report"] is True and nm["veto_url"] is None


def test_only_the_captain_is_offered_the_report_link(client, event):
    sign_in(client, PLAYER)
    assert client.get("/api/session").json()["next_match"]["report"] is False


@pytest.mark.parametrize("who", [None, STRANGER])
def test_the_session_names_no_match_for_someone_on_no_roster(client, event, who):
    if who:
        sign_in(client, who)
    assert client.get("/api/session").json()["next_match"] is None


def test_the_session_names_no_match_before_the_schedule_is_released(client, event):
    event.published = set()
    sign_in(client, PLAYER)
    assert client.get("/api/session").json()["next_match"] is None
    assert "Your next match" not in client.get("/me").text  # control: the page agrees
