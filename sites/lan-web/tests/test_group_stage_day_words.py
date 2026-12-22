"""The rules and playoffs pages name the days an edition really plays on: group
rounds on two days for a format that starts on Friday, Saturday only without one."""
import datetime
import html
import re
from dataclasses import replace

import pytest

from app import bracket, config, ics, seeding
from app import schedule as S
from test_lan_2027_format import SAT, SUN, ed, staff  # noqa: F401  (fixtures)

ONE_DAY = ics.Days("philly-2026", "Philly 2026", "", SAT, SUN, ())


def _text(resp):
    assert resp.status_code == 200
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", resp.text, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())


@pytest.fixture
def pages(ed, staff, fake_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "get_matches", lambda ed=None: [])
    monkeypatch.setattr(bracket, "get_bracket", lambda ed=None: [])
    fake_db.add("FROM lan_teams", []).add("FROM lan_schedule", []).add("FROM lan_bracket", [])
    return staff


@pytest.fixture
def one_day(pages, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, edition="philly-2026"))
    monkeypatch.setattr(S, "edition", lambda: "philly-2026")
    monkeypatch.setattr(seeding, "edition", lambda: "philly-2026")
    monkeypatch.setattr(ics, "days", lambda: ONE_DAY)
    return pages


def test_the_2027_rules_give_the_group_stage_two_days(pages):
    text = _text(pages.get("/rules"))
    assert "In the evening the group stage opens : rounds 1, 2, best-of-one." in text
    assert "single map each (best-of-one), the first 2 on Friday evening." in text
    assert "See the group schedule" in text and "seeds from the final group standings; finals Sunday evening" in text
    assert "2 Group schedule. Those seeds" in text and "3 Group standings. Group results" in text
    assert "the Play-in included, on Saturday evening" in text
    for stale in ("Saturday schedule", "Saturday standings", "Saturday's final"):
        assert stale not in text


def test_a_one_day_group_stage_stays_on_saturday(one_day):
    text = _text(one_day.get("/rules"))
    assert "Friday Draft event" in text and "Saturday Group stage — 14 teams, 6 rounds" in text
    assert "Sunday Playoffs — best-of-three (the play-in is best-of-one)" in text
    assert "group stage opens" not in text and "on Friday evening" not in text and "on Saturday evening" not in text


def test_the_day_names_follow_the_editions_dates(ed, monkeypatch):  # noqa: F811
    shift = datetime.timedelta(days=1)
    monkeypatch.setattr(ics, "days", lambda: ics.Days("philly-2027", "", "", SAT + shift, SUN + shift, (SAT,)))
    f = bracket.format_facts(14)
    assert (f["draft_day"], f["early_day"], f["group_day"], f["playoff_day"]) == (
        "Saturday", "Saturday", "Sunday", "Monday")


def test_an_edition_with_no_dates_keeps_the_usual_days(ed, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ics, "days", lambda: None)
    f = bracket.format_facts(14)
    assert (f["draft_day"], f["group_day"], f["playoff_day"]) == ("Friday", "Saturday", "Sunday")


def test_the_playoffs_page_seeds_from_the_group_standings(pages, monkeypatch):
    text = _text(pages.get("/bracket"))
    assert "Teams seed in automatically from the final group standings" in text
    assert "Saturday's" not in text and "Saturday standings" not in text
