"""A group result corrected after the bracket is drawn: staff are told on the
schedule, the bracket and the staff page, and nothing moves by itself."""
import pytest

from app import bracket
from app import schedule as sched
from test_event_tables_per_edition import lite, running  # noqa: F401  (fixtures)
from test_watch_match_under_way import SAT, weekend  # noqa: F401  (fixture)

WARNING = "group standings changed after the bracket was drawn"


@pytest.fixture
def drawn(weekend):  # noqa: F811
    w = weekend.at(SAT, "20:00")
    for m in sched.get_matches():
        w.result(m, *((5, 2) if m["team_a_id"] < m["team_b_id"] else (2, 5)))
    return w.post("/admin/bracket/generate")


def correct(w):
    """The top seed's games all turned round: it no longer stands first."""
    top = bracket._stored_rank_map()[1]
    for m in sched.get_matches():
        if top in (m["team_a_id"], m["team_b_id"]):
            w.result(m, *((0, 9) if m["team_a_id"] == top else (9, 0)))
    return top


def said(w, path):
    # The staff home page needs tables this field does not have; its text is held below.
    return WARNING in w.client.get(path).text


def test_nothing_is_said_while_the_seeds_match_the_standings(drawn):
    assert bracket.seeds_moved() is None
    assert not said(drawn, "/schedule") and not said(drawn, "/bracket")


def test_a_correction_that_moves_a_team_warns_and_changes_no_seed(drawn):
    before = bracket._stored_rank_map()
    correct(drawn)
    assert said(drawn, "/schedule") and said(drawn, "/bracket")
    assert "Regenerate the bracket to use the new order" in drawn.client.get("/bracket").text
    assert bracket._stored_rank_map() == before
    drawn.post("/admin/bracket/regenerate")
    assert not said(drawn, "/bracket") and bracket._stored_rank_map() != before


def test_once_a_series_is_played_staff_are_told_it_cannot_be_regenerated(drawn):
    key = next(r["mkey"] for r in bracket.get_bracket() if r["team_a_id"] and r["team_b_id"])
    drawn.post("/bracket/report", mkey=key, score_a="1", score_b="0")
    correct(drawn)
    assert "cannot be regenerated" in drawn.client.get("/bracket").text


def test_a_correction_that_moves_nobody_is_quiet(drawn):
    m = next(m for m in sched.get_matches() if m["team_a_id"] < m["team_b_id"])
    drawn.result(m, 6, 2)
    assert bracket.seeds_moved() is None


def test_players_are_not_shown_the_warning(drawn):
    correct(drawn)
    drawn.client.cookies.clear()
    assert not said(drawn, "/schedule") and not said(drawn, "/bracket")


def test_the_staff_page_lists_it_with_the_other_work():
    from app.templating import templates
    src = templates.env.loader.get_source(templates.env, "admin.html")[0]
    assert WARNING in src.replace("The group", "group") and src.count("result_flags or seeds_moved or stranded") == 2
