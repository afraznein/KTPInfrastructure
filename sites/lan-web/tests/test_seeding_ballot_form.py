"""A seeding ballot with a mistake comes back as typed, with the mistake named."""
import re

import pytest

from app.routes import poll_routes
from conftest import sign_in

IDENT = {"player_id": 1, "discord_id": 5, "discord_name": "c", "display_name": "c",
         "steam_id": "STEAM_0:0:1", "is_captain": 1, "team_id": 3,
         "team_name": "Mine", "team_tag": "M", "seed": None, "registered_by": None,
         "approved_at": None}
TEAMS = [{"id": i, "name": f"Team {i}", "tag": "", "seed": None} for i in (3, 4, 5, 6)]


@pytest.fixture
def ballot(client, fake_db, monkeypatch):
    fake_db.add("FROM lan_players p", IDENT)
    fake_db.add("SELECT id, name, tag, seed FROM lan_teams", TEAMS)
    fake_db.add("FROM lan_seed_ballots WHERE voting_team_id", [])
    monkeypatch.setattr(poll_routes.seeding, "poll_is_open", lambda: True)
    saved = []
    monkeypatch.setattr(poll_routes.seeding, "save_ballot",
                        lambda tid, ranks, submitted_by=None: saved.append(ranks))
    sign_in(client, 5)
    return saved


def _selected(html, tid):
    sel = re.search(rf'<select name="rank_{tid}"[^>]*>(.*?)</select>', html, re.S).group(1)
    m = re.search(r'<option value="(\d+)" selected>', sel)
    return int(m.group(1)) if m else None


def test_a_repeated_rank_keeps_every_choice_and_names_the_rank(client, ballot):
    r = client.post("/poll", data={"rank_4": "1", "rank_5": "1", "rank_6": "3"})
    assert r.status_code == 400 and ballot == []
    assert "Rank 1 is used more than once" in r.text
    assert (_selected(r.text, 4), _selected(r.text, 5), _selected(r.text, 6)) == (1, 1, 3)


def test_a_missing_rank_keeps_the_others(client, ballot):
    r = client.post("/poll", data={"rank_4": "2", "rank_6": "1"})
    assert r.status_code == 400 and "Give every team a rank" in r.text
    assert (_selected(r.text, 4), _selected(r.text, 5), _selected(r.text, 6)) == (2, None, 1)


def test_a_clean_ballot_still_saves_and_goes_to_seeds(client, ballot):
    r = client.post("/poll", data={"rank_4": "2", "rank_5": "3", "rank_6": "1"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/seeds")
    assert ballot == [{4: 2, 5: 3, 6: 1}]


def test_each_rank_select_names_its_team(client, ballot):
    html = client.get("/poll").text
    assert 'aria-label="Rank for Team 4"' in html


@pytest.mark.parametrize("ranks, others, ok", [
    ({1: 1, 2: 2}, [1, 2], True),
    ({1: 1, 2: 1}, [1, 2], False),
    ({1: 1}, [1, 2], False),
    ({1: 1, 2: 3}, [1, 2], False),
    ({1: 1, 2: 2, 9: 3}, [1, 2], False),
])
def test_ballot_problem(ranks, others, ok):
    assert (poll_routes.ballot_problem(ranks, others) == "") is ok
