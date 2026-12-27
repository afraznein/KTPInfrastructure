"""Saving a result that throws another one away, or that looks like a slip, is
put back as a question naming what is lost. Nothing is refused outright."""
import html
import re

import pytest

from app import bracket, seeding
from app import schedule as sched
from test_event_tables_per_edition import lite, running  # noqa: F401  (fixtures)
from test_dropped_team_and_format_fit import play_groups, series, weekend  # noqa: F401  (fixtures)
from test_watch_match_under_way import FRI, SAT
from test_watch_match_under_way import weekend as drawn  # noqa: F401  (fixture)


def _question(r):
    block = r.text[r.text.index('class="staff-ask"'):]
    return html.unescape(re.search(r"<p>(.*?)</p>", block, re.S).group(1))


def _yes(w, r):
    """Press the question's own button: its form, resubmitted as the page wrote it."""
    block = r.text[r.text.index('class="staff-ask"'):]
    block = block[:block.index("</form>")]
    fields = {k: html.unescape(v) for k, v in re.findall(r'name="(\w+)" value="([^"]*)"', block)}
    return w.client.post(re.search(r'action="([^"]+)"', block).group(1), data=fields,
                         headers={"accept": "text/html"})


@pytest.fixture
def played(weekend):  # noqa: F811
    """The bracket drawn, a play-in reported and the series it feeds played too."""
    w = weekend
    play_groups(w.at(SAT, "18:00"))
    w.post("/admin/bracket/generate")
    layout = {m["key"]: m for m in bracket.active_matches()}
    fed = next(m for m in layout.values() if m["a"].startswith("W:PI") or m["b"].startswith("W:PI"))
    first = next(s[2:] for s in (fed["a"], fed["b"]) if s.startswith("W:PI"))
    for key in [k for s in (fed["a"], fed["b"]) if s.startswith("W:") for k in [s[2:]]] + [fed["key"]]:
        need = str(bracket.wins_for(layout[key]["best_of"]))
        w.post("/bracket/report", mkey=key, score_a=need, score_b="0")
    w.first, w.fed = first, fed["key"]
    w.need = str(bracket.wins_for(layout[first]["best_of"]))
    return w


def test_flipping_a_fed_series_names_the_result_it_clears(played):
    w, label = played, bracket.BY_KEY[played.fed]["label"]
    before = series()[w.fed]
    r = w.client.post("/bracket/report", data={"mkey": w.first, "score_a": "0", "score_b": w.need})
    assert r.status_code == 409
    want = f"{before['score_a']}–{before['score_b']}"
    assert f"{label}'s result ({want}) will be cleared" in _question(r)
    assert series()[w.fed]["score_a"] == before["score_a"]          # nothing written yet
    assert series()[w.first]["score_a"] == int(w.need)
    done = _yes(w, r)
    assert done.status_code == 200
    assert series()[w.fed]["status"] == "pending" and series()[w.first]["score_a"] == 0
    said = html.unescape(done.text)
    assert f"{label}'s result ({want}) was cleared, because the teams changed." in said
    assert "in the result log" in said


def test_a_forfeit_that_flips_a_fed_series_asks_too(played):
    w = played
    r = w.client.post("/admin/bracket/forfeit", data={"mkey": w.first, "winner": "b", "kind": "noshow"})
    assert r.status_code == 409 and "will be cleared" in _question(r)
    assert series()[w.fed]["status"] == "final"
    _yes(w, r)
    assert series()[w.fed]["status"] == "pending" and series()[w.first]["score_a"] is None


def test_a_correction_that_keeps_the_winner_asks_nothing(played):
    w = played
    r = w.client.post("/admin/bracket/forfeit", data={"mkey": w.first, "winner": "a", "kind": "forfeit"},
                      follow_redirects=False)
    assert r.status_code == 303 and series()[w.fed]["status"] == "final"


def test_a_score_over_a_no_show_asks_and_then_replaces_it(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    m = w.match(1)
    w.post("/admin/schedule/forfeit", match_id=str(m["id"]), winner="a", kind="noshow")
    r = w.client.post("/schedule/report", data={"match_id": str(m["id"]), "score_a": "1", "score_b": "4"})
    assert r.status_code == 409
    assert _question(r) == (f"This match is recorded as a no-show win for {m['a_name']}. "
                            "Replace it with a played score of 1–4?")
    assert w.match(1)["score_a"] is None
    assert _yes(w, r).status_code == 200
    assert (w.match(1)["score_a"], w.match(1)["score_b"]) == (1, 4)


def test_a_very_high_score_asks_and_can_still_be_saved(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    m = w.match(1)
    r = w.client.post("/schedule/report", data={"match_id": str(m["id"]), "score_a": "999", "score_b": "2"})
    assert r.status_code == 409 and "You typed 999" in _question(r)
    assert w.match(1)["status"] == "pending"
    _yes(w, r)
    assert w.match(1)["score_a"] == 999


def test_an_ordinary_score_asks_nothing(weekend):  # noqa: F811
    w = weekend.at(FRI, "20:00")
    w.result(w.match(1), 30, 2)
    assert w.match(1)["score_a"] == 30


def _places(w, order):
    return {f"place_{i}": str(t) for i, t in enumerate(order, 1)}


def test_a_short_list_of_places_says_how_many_are_left_out(weekend):  # noqa: F811
    w = weekend
    ids = [t["id"] for t in sched.seed_map().values()]
    r = w.client.post("/admin/placements/set", data=_places(w, ids[:1]))
    assert r.status_code == 409
    assert _question(r) == "Publish 1 of 14 places? 13 teams will not be listed."
    assert not seeding.get_setting("final_placements")
    assert "Published 1 place." in _yes(w, r).text
    assert seeding.get_setting("final_placements") == f"[{ids[0]}]"


def test_a_full_list_publishes_and_says_so(weekend):  # noqa: F811
    ids = [t["id"] for t in sched.seed_map().values()]
    r = weekend.client.post("/admin/placements/set", data=_places(weekend, ids))
    assert r.status_code == 200 and "Published 14 places." in r.text


def test_a_team_placed_twice_comes_back_with_the_choices_kept(weekend):  # noqa: F811
    teams = list(sched.seed_map().values())
    ids = [t["id"] for t in teams]
    r = weekend.client.post("/admin/placements/set", data=_places(weekend, [ids[3], ids[3]] + ids[4:]))
    assert r.status_code == 400
    assert f"{teams[3]['name']} was chosen more than once." in html.unescape(r.text)
    slot = r.text[r.text.index('name="place_3"'):]
    assert f'<option value="{ids[4]}" selected>' in slot[:slot.index("</select>")]
    assert not seeding.get_setting("final_placements")
