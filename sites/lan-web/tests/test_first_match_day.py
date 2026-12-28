"""When Round 1 starts, said on every page a team reads before booking travel, and
always the same start the public calendar gives."""
import datetime as dtm
import json
import re

import pytest

from app import schedule as S
from app import terms, weekend
from test_lan_2027_format import FRI, SAT, SUN, ed  # noqa: F401  (fixture)

LINE = "Round 1 starts Friday at 7:00 PM. Times can still move."


@pytest.fixture
def before(ed, monkeypatch):  # noqa: F811
    monkeypatch.setattr(weekend, "_today", lambda now=None: FRI - dtm.timedelta(days=60))
    return ed


def test_the_line_names_the_calendars_own_start(before, client):
    feed = client.get("/schedule.ics").text
    start = re.search(r"DTSTART:(\d{8}T\d{6})\r\nDTEND:\S+\r\nSUMMARY:Friday — Round 1", feed).group(1)
    assert dtm.datetime.strptime(start, "%Y%m%dT%H%M%S") == dtm.datetime(2027, 7, 16, 19, 0)
    assert weekend.first_match_line() == LINE


def test_the_line_follows_a_start_or_day_staff_move(before):
    before[S.round_starts_key()] = json.dumps({"1": 20 * 60})
    assert weekend.first_match_line().startswith("Round 1 starts Friday at 8:00 PM.")
    before[S.round_starts_key()] = "{}"
    before[S.round_days_key()] = json.dumps({"1": 0})
    assert weekend.first_match_line().startswith("Round 1 starts Saturday at ")


def test_no_line_without_dates_or_once_it_is_past(before, monkeypatch):
    from app import ics
    monkeypatch.setattr(weekend, "_today", lambda now=None: SAT)
    assert weekend.first_match_line() == ""
    monkeypatch.setattr(ics, "days", lambda: None)
    assert weekend.first_match_line() == ""


@pytest.mark.parametrize("path", ["/venue", "/registration"])
def test_the_pages_a_team_books_from_say_it(path, before, client, fake_db, monkeypatch):
    from app import registration as reg
    monkeypatch.setattr(reg, "team_count", lambda *a, **k: 13)
    monkeypatch.setattr(reg, "pending_count", lambda *a, **k: 0)
    monkeypatch.setattr(reg, "seats", lambda *a, **k: {"taken": 90, "total": 84})
    record = terms.Edition(key="philly-2027", starts_on=FRI, ends_on=SUN)
    monkeypatch.setattr(terms, "edition_record", lambda *a, **k: record)
    r = client.get(path)
    assert r.status_code == 200
    body = " ".join(re.sub(r"<[^>]+>", " ", r.text).split())
    assert LINE in body and "plan to be in the building by then" in body


def test_the_strip_gives_the_playoffs_their_saturday_evening(before):
    notes = {s["label"]: s["note"] for s in weekend.stages(False, [])}
    assert notes["Group stage"] == "Friday and Saturday"
    assert notes["Playoffs"] == "Saturday evening and Sunday"
