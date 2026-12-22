"""The AntiCheat setup rule names a day only for an event that opens early, and
a demo's group round is named by its round, not by a weekday."""
import datetime

import pytest

from app import demos, ics, rules_text
from app import schedule as sched
from test_lan_2027_format import ed  # noqa: F401  (fixture: the 2027 edition)


def _setup_rule(monkeypatch, stored=None):
    monkeypatch.setattr(rules_text, "_row", lambda edition: stored)
    doc, _version = rules_text.load("philly-2027")
    return next(r["body"] for r in rules_text.section(doc, "rules-3")["rules"]
                if "International players" in r["body"])


def test_an_event_opening_on_friday_says_friday(ed, monkeypatch):  # noqa: F811
    assert "find Nein before Friday's first round to get your account set up." in _setup_rule(monkeypatch)


def test_the_day_follows_the_event(ed, monkeypatch):  # noqa: F811
    thursday = datetime.date(2027, 7, 15)
    monkeypatch.setattr(sched, "round_days", lambda: {1: thursday, 2: thursday + datetime.timedelta(1)})
    assert "before Thursday's first round" in _setup_rule(monkeypatch)


@pytest.mark.parametrize("days", [None, ics.Days(
    "lan-x", "LAN X", "", datetime.date(2027, 7, 17), datetime.date(2027, 7, 17), ())])
def test_an_event_with_no_early_round_names_no_day(monkeypatch, days):
    monkeypatch.setattr(ics, "days", lambda: days)
    rule = _setup_rule(monkeypatch)
    assert "find Nein before the first round to get your account set up." in rule
    assert "day's first round" not in rule


def test_saved_rules_are_shown_as_saved(ed, monkeypatch):  # noqa: F811
    import json
    text = json.dumps(rules_text.default_doc())
    assert "before the first round to get" in _setup_rule(monkeypatch, {"doc": text, "version": 3})


def test_the_shipped_text_holds_the_phrase_the_day_goes_into():
    assert rules_text.DEFAULT_PATH.read_text(encoding="utf-8").count(rules_text.FIRST_ROUND) == 1


def test_a_group_demo_is_labelled_by_round_and_keeps_its_value(monkeypatch):
    monkeypatch.setattr(sched, "get_matches", lambda *a: [
        {"id": 12, "round": 1, "team_a_id": 3, "team_b_id": 4, "a_name": "A", "b_name": "B"}])
    monkeypatch.setattr(demos.bracket, "get_bracket", lambda *a: [])
    assert demos.team_matches(3) == [{"value": "sat:12", "label": "Group R1 vs B"}]
    assert demos.label_maps()[0] == {12: "Group R1: A v B"}
