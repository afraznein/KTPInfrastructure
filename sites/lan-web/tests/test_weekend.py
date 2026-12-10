"""The schedule's now and next rounds, finished rounds folded away, and the
compact weekend line at the head of Schedule and Playoffs."""
import datetime as dtm
import re

import pytest

from app import seeding, weekend
from test_any_field_pages import _field
from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import edition, sdb  # noqa: F401  (fixtures)

SAT = dtm.date(2027, 7, 17)


def _m(rnd, status, i):
    return {"round": rnd, "status": status, "id": i}


def test_nothing_played_marks_nothing_until_the_group_day():
    ms = [_m(1, "pending", 1), _m(2, "pending", 2)]
    assert weekend.round_states(ms, SAT, today=SAT - dtm.timedelta(days=30)) == {1: "", 2: ""}
    assert weekend.round_states(ms, None) == {1: "", 2: ""}
    assert weekend.round_states(ms, SAT, today=SAT) == {1: "next", 2: ""}


def test_the_first_unfinished_round_is_now_and_the_one_after_is_next():
    ms = [_m(1, "final", 1), _m(1, "final", 2), _m(2, "final", 3), _m(2, "live", 4),
          _m(3, "pending", 5), _m(4, "pending", 6)]
    assert weekend.round_states(ms, SAT, today=SAT) == {1: "done", 2: "now", 3: "next", 4: ""}


def test_between_rounds_the_next_unplayed_round_is_now():
    ms = [_m(1, "final", 1), _m(2, "pending", 2), _m(3, "pending", 3)]
    assert weekend.round_states(ms, None) == {1: "done", 2: "now", 3: "next"}


def test_every_round_final_leaves_no_marker():
    ms = [_m(1, "final", 1), _m(2, "final", 2)]
    assert weekend.round_states(ms, None) == {1: "done", 2: "done"}


def _played(fake_db):
    """A 4-team field three rounds in: round 1 final, round 2 under way, round 3 to play."""
    rows = []
    pairs = [(1, 101, 104), (1, 102, 103), (2, 101, 103), (2, 104, 102), (3, 101, 102), (3, 103, 104)]
    status = {1: "final", 2: "live", 3: "pending"}
    for i, (rnd, a, b) in enumerate(pairs, 1):
        st = status[rnd]
        if rnd == 2 and i == 4:
            st = "final"
        done = st == "final"
        rows.append({"id": i, "round": rnd, "station": i, "map": "dod_anzio", "status": st,
                     "team_a_id": a, "team_b_id": b, "score_a": 5 if done else None,
                     "score_b": 3 if done else None, "winner_team_id": a if done else None,
                     "a_name": f"Team {a - 100}", "a_tag": "", "a_seed": a - 100,
                     "b_name": f"Team {b - 100}", "b_tag": "", "b_seed": b - 100})
    fake_db.add("FROM lan_schedule m JOIN lan_teams ta", rows)
    return _field(fake_db, 4)


@pytest.fixture
def published(monkeypatch):
    monkeypatch.setattr(seeding, "reveal_schedule", lambda *a: True)


def test_the_schedule_marks_now_and_next_and_folds_finished_rounds(client, fake_db, published):
    _played(fake_db)
    html = client.get("/schedule").text
    assert re.search(r'<details class="sched-round-block sched-done" id="round-1" data-view>\s*'
                     r'<summary class="sched-round"><h3>Round 1', html)
    assert html.count('class="sched-round-block sched-done"') == 1
    assert html.count("</details>") >= 1 and "&lt;/" not in html
    assert re.search(r'id="round-2">\s*<div class="sched-round">\s*<h3>Round 2[^<]*</h3>'
                     r'<span class="sched-mark now">Now</span>', html)
    assert re.search(r'<h3>Round 3[^<]*</h3><span class="sched-mark">Next</span>', html)
    # Rounds still to play come first; the finished one sits under its own heading after them.
    assert html.index('id="round-2"') < html.index("Finished rounds") < html.index('id="round-1"')
    # The folded round keeps every match and its anchor, and a link to one opens it.
    assert 'id="match-1"' in html and 'id="match-2"' in html
    assert 'closest("details.sched-done")' in html


def test_the_weekend_line_heads_schedule_and_playoffs(client, fake_db, published):
    _played(fake_db)
    for path in ("/schedule", "/bracket"):
        html = client.get(path).text
        line = re.search(r'<ol class="wline wline--compact"[^>]*>(.*?)</ol>', html, re.S).group(1)
        states = re.findall(r'<li class="(\w+)">\s*<(?:a|span) class="wl-label"[^>]*>([^<]+)<', line)
        assert states == [("done", "Registration"), ("done", "Field set"), ("now", "Group stage"),
                          ("next", "Playoffs"), ("next", "Champion")]
        assert "round 2 of 3 now" in line
        assert line.count('aria-current="step"') == 1
        # It sits between the heading and the tabs.
        assert html.index("</h1>") < html.index('class="wline') < html.index('class="sched-tabs"')


def test_the_held_page_carries_no_weekend_line(client, sdb, field):
    html = client.get("/schedule").text
    assert "The schedule is drawn once registration closes" in html
    assert "wline" not in html
