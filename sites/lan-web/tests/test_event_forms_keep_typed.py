"""A refused event-weekend form comes back with what was typed and why, not an error page."""
import re

import pytest

from app import awards, bracket, mapskip, result_flags, veto
from app import schedule as sched
from conftest import sign_in
from test_match_views import CAPTAIN, event  # noqa: F401  (fixture)


def _input(html, form_marker, name):
    form = re.search(rf'<form[^>]*>(?:(?!</form>).)*{re.escape(form_marker)}.*?</form>', html, re.S)
    assert form, form_marker
    m = re.search(rf'name="{name}"[^>]*value="([^"]*)"|value="([^"]*)"[^>]*name="{name}"', form.group(0))
    return (m.group(1) or m.group(2)) if m else None


@pytest.fixture
def group(event, client):
    event.rules.insert(0, ("FROM lan_schedule WHERE id=%s",
                           lambda p: {"team_a_id": 105, "team_b_id": 101, "status": "pending"} if p[0] == 7 else None))
    sign_in(client, CAPTAIN)
    return event


def test_a_bad_group_score_comes_back_typed(client, group):
    r = client.post("/schedule/report", data={"match_id": "7", "score_a": "3", "score_b": "-1"})
    assert r.status_code == 400 and group.writes == []
    assert 'role="alert"' in r.text and "whole numbers from 0 to" in r.text
    assert _input(r.text, 'name="match_id" value="7"', "score_a") == "3"
    assert _input(r.text, 'name="match_id" value="7"', "score_b") == "-1"
    # Only the refused match's form holds the typed values.
    assert r.text.count('value="-1"') == 1


def test_a_score_the_rules_refuse_comes_back_with_the_reason(client, group, monkeypatch):
    def refuse(*a, **k):
        raise ValueError("A group match cannot end in a tie of 0-0.")
    monkeypatch.setattr(sched, "report_result", refuse)
    r = client.post("/schedule/report", data={"match_id": "7", "score_a": "0", "score_b": "0"})
    assert r.status_code == 400 and "cannot end in a tie of 0-0" in r.text
    assert _input(r.text, 'name="match_id" value="7"', "score_a") == "0"


def test_the_refused_page_does_not_reload_itself(client, group):
    r = client.post("/schedule/report", data={"match_id": "7", "score_a": "x", "score_b": "1"})
    assert r.status_code == 400 and "data-refresh=" not in r.text
    assert "data-refresh=" in client.get("/schedule").text


def test_a_good_group_score_still_saves(client, group, monkeypatch):
    saved = []
    monkeypatch.setattr(sched, "report_result", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(result_flags, "tell_other_captain", lambda *a, **k: None)
    r = client.post("/schedule/report", data={"match_id": "7", "score_a": "3", "score_b": "1"},
                    follow_redirects=False)
    assert r.status_code == 303 and saved


def test_a_refused_flag_keeps_its_note(client, group, monkeypatch):
    m = {"team_a_id": 105, "team_b_id": 101, "score_a": 100, "score_b": 90,
         "a_name": "Team 5", "b_name": "Team 1"}
    monkeypatch.setattr(result_flags, "match", lambda scope, ref: m)
    monkeypatch.setattr(result_flags, "last_reporter", lambda scope, ref: CAPTAIN)
    monkeypatch.setattr(result_flags, "notices", lambda scope, rows, ident: [
        dict(m, scope="schedule", ref="7", label="Round 2", flagged=False)])
    r = client.post("/result/flag", data={"scope": "schedule", "ref": "7", "note": "it was 90-100"})
    assert r.status_code == 400 and "You reported this result" in r.text
    assert _input(r.text, 'name="ref" value="7"', "note") == "it was 90-100"


@pytest.fixture
def series(fake_db, client, monkeypatch):
    from test_any_field_pages import _field
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": 1, "label": "s"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    fake_db.add("SELECT team_a_id, team_b_id FROM lan_bracket WHERE mkey=%s",
                {"team_a_id": 101, "team_b_id": 102})
    slot = {"mkey": "UB1", "team_a_id": 101, "team_b_id": 102, "a_name": "Team 1", "b_name": "Team 2",
            "status": "scheduled", "score_a": None, "score_b": None, "winner_team_id": None,
            "station": None, "forfeit": None, "map": None}
    _field(fake_db, 10)
    fake_db.rules.insert(0, ("FROM lan_bracket b", [slot]))
    first = bracket.layout_for(10)["matches"][0]["key"]
    slot["mkey"] = first
    sign_in(client, 1)
    return first


def test_a_bad_series_score_comes_back_typed(client, series):
    r = client.post("/bracket/report", data={"mkey": series, "score_a": "2", "score_b": "abc"})
    assert r.status_code == 400 and "series scores as whole numbers" in r.text
    assert _input(r.text, f'name="mkey" value="{series}"', "score_a") == "2"
    assert _input(r.text, f'name="mkey" value="{series}"', "score_b") == "abc"


def test_a_series_score_the_rules_refuse_comes_back(client, series, monkeypatch):
    def refuse(*a, **k):
        raise ValueError("A best-of-three ends at 2 maps.")
    monkeypatch.setattr(bracket, "report_series", refuse)
    r = client.post("/bracket/report", data={"mkey": series, "score_a": "3", "score_b": "0"})
    assert r.status_code == 400 and "ends at 2 maps" in r.text
    assert _input(r.text, f'name="mkey" value="{series}"', "score_a") == "3"


# ── map-skip ballot ───────────────────────────────────────────────────────
IDENT = {"player_id": 1, "discord_id": 5, "discord_name": "c", "display_name": "c",
         "steam_id": "STEAM_0:0:1", "is_captain": 1, "team_id": 3, "team_name": "Mine",
         "team_tag": "M", "seed": None, "registered_by": None, "approved_at": "2027-01-01"}


@pytest.fixture
def captain(client, fake_db):
    fake_db.add("FROM lan_players p", IDENT)
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    sign_in(client, 5)
    return fake_db


def test_a_map_outside_the_pool_returns_the_ballot_with_the_reason(client, captain, monkeypatch):
    captain.add("SELECT id, name, tag FROM lan_teams", [{"id": 3, "name": "Mine", "tag": "M"}])
    captain.add("FROM lan_settings", None)
    monkeypatch.setattr(mapskip, "poll_is_open", lambda: True)
    # Seven maps against six rounds, so there is a map to skip.
    monkeypatch.setattr(mapskip, "pool_maps", lambda: ["dod_anzio", "dod_flash", "dod_a", "dod_b",
                                                       "dod_c", "dod_d", "dod_e"])
    monkeypatch.setattr(mapskip, "get_team_ballot", lambda tid: "dod_flash")
    r = client.post("/mappoll", data={"skip_map": "dod_nowhere"})
    assert r.status_code == 400 and "Pick one map from the pool" in r.text
    assert 'name="skip_map" value="dod_flash"' in r.text and "Submit Ballot" in r.text


# ── veto ──────────────────────────────────────────────────────────────────
def test_a_refused_pick_keeps_the_chosen_map_and_side(client, captain, monkeypatch):
    st = {"mkey": "UB1", "label": "Upper 1", "best_of": 3, "supported": True, "ready": True,
          "complete": False, "current_team": 3, "ts_name": "Mine", "ls_name": "Them",
          "current": {"actor": "TS", "action": "pick"}, "remaining": ["dod_anzio", "dod_flash"],
          "sides": ["Allies", "Axis"], "steps": [], "maps": []}
    monkeypatch.setattr(veto, "get_state", lambda mkey: st)
    captain.add("SELECT v FROM lan_settings", {"v": "1"})

    def refuse(*a):
        raise ValueError("That map isn't available to pick.")
    monkeypatch.setattr(veto, "act", refuse)
    r = client.post("/veto/UB1/act", data={"map": "dod_flash", "side": "Axis"})
    assert r.status_code == 400, r.text[:300]
    assert "isn&#39;t available to pick" in r.text
    assert '<option value="dod_flash" selected>' in r.text
    assert '<option value="Axis" selected>' in r.text


# ── award vote ────────────────────────────────────────────────────────────
def test_a_refused_award_vote_keeps_the_choice(client, captain, monkeypatch):
    captain.add("FROM lan_settings", None)
    monkeypatch.setattr(awards, "my_votes", lambda voter: {})
    monkeypatch.setattr(awards, "all_awards", lambda: [
        {"id": 7, "slug": "mvp", "title": "MVP", "kind": "player", "is_open": 1}])
    monkeypatch.setattr(awards, "targets", lambda kind: [{"id": 1, "label": "One"},
                                                        {"id": 2, "label": "Two"}])
    monkeypatch.setattr(awards, "total_votes", lambda aid: 0)

    def refuse(*a):
        raise ValueError("Voting for this award is closed.")
    monkeypatch.setattr(awards, "cast_vote", refuse)
    r = client.post("/awards/vote", data={"award_id": "7", "target_id": "2"})
    assert r.status_code == 400 and "Voting for this award is closed." in r.text
    assert '<option value="2" selected>' in r.text
