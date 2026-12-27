"""A fourteen-team field, end to end: the seeding poll, the Saturday draw staff
can choose (fairest by default), the group stage played out, and the Sunday
bracket drawn from its standings."""
import re
from collections import Counter

import pytest

from app import auth, bracket, seeding, standings
from app import schedule as S
from app.config import edition
from app.routes import poll_routes

from conftest import sign_in

N = 14
STAFF = 999999999999999999
TEAM_IDS = [500 + i for i in range(1, N + 1)]   # 501 is the strongest


def _legal(rounds, n=N):
    pairs = [tuple(sorted(p)) for rnd in rounds for p in rnd]
    assert len(pairs) == len(set(pairs)), "a rematch"
    for i, rnd in enumerate(rounds, 1):
        seen = [x for p in rnd for x in p]
        assert sorted(seen) == list(range(1, n + 1)), f"round {i}: a team missing or playing twice"
        if i <= 3:
            assert not any(a <= 4 and b <= 4 for a, b in rnd), "top four meet before Round 4"
    assert (1, 2) in [tuple(sorted(p)) for p in rounds[-1]], "1 v 2 is not the closer"


# ── the three draws, recomputed from the tables ───────────────────────────
def test_fourteen_has_three_legal_draws():
    assert set(S.DRAW_OPTIONS[14]) == {"locked", "balanced", "fairest"}
    for rounds in S.DRAW_OPTIONS[14].values():
        assert len(rounds) == S.group_rounds(14) == 6
        _legal(rounds)


def test_the_fourteen_team_draws_score_as_their_labels_say():
    st = {k: S._draw_stats(r, 14) for k, r in S.DRAW_OPTIONS[14].items()}
    assert st["locked"]["variance"] == pytest.approx(132 / 14)
    assert (st["locked"]["min"], st["locked"]["max"], st["locked"]["top4_clashes"]) == (40, 49, 3)
    assert st["balanced"]["variance"] == pytest.approx(88 / 14)
    assert (st["balanced"]["min"], st["balanced"]["max"], st["balanced"]["top4_clashes"]) == (41, 50, 6)
    assert st["fairest"]["variance"] == pytest.approx(2 / 14)
    assert (st["fairest"]["min"], st["fairest"]["max"], st["fairest"]["top4_clashes"]) == (44, 46, 4)
    assert st["fairest"]["top4_missing"] == ["1 v 4", "2 v 3"]
    assert all(s["has_1v2"] for s in st.values())


def test_the_fairest_fourteen_is_the_floor():
    # Slates sum to 6 * 15 * 14, so they average 45; seven odd seeds make every slate
    # equal impossible, and deviations summing to zero then need a sum of squares of 2.
    assert S.even_slates_possible(14) is False
    assert S._draw_stats(S.SCHEDULE_14_FAIREST, 14)["variance"] * 14 == pytest.approx(2)


def test_the_frozen_fourteen_is_what_the_generator_draws():
    assert S.schedule_for(14) is S.SCHEDULE_14
    assert [sorted(r) for r in S.SCHEDULE_14] == S.generated_schedule(14)


def test_ten_and_twelve_keep_locked_as_their_default_and_share_one_setting():
    assert S.default_draw(10) == S.default_draw(12) == "locked"
    assert S.draw_setting(10) == S.draw_setting(12) == "active_draw"
    assert S.default_draw(14) == "fairest"
    assert S.draw_setting(14) == "active_draw_14"
    assert seeding.setting_key("active_draw_14", "x") == "active_draw_14:x"


def test_thirteen_stays_unsearched_by_design():
    assert 13 not in S.DRAW_OPTIONS and not S.sos_field(13)


# ── the weekend ───────────────────────────────────────────────────────────
@pytest.fixture
def event(fake_db, monkeypatch):
    """A fourteen-team edition held in memory, with the app's own writes applied to it."""
    state = {
        "teams": {t: {"id": t, "name": f"Team {t - 500}", "tag": f"T{t - 500}", "seed": None}
                  for t in TEAM_IDS},
        "settings": {}, "schedule": [], "bracket": [],
    }
    fake_db.admins = [{"discord_id": STAFF, "label": "staff"}]
    fake_db.add("FROM lan_admins ORDER BY added_at", lambda p: fake_db.admins)
    fake_db.add("SELECT COUNT(*) AS c FROM lan_teams", {"c": N})
    fake_db.add("SELECT id FROM lan_teams WHERE", [{"id": t} for t in TEAM_IDS])
    fake_db.add("FROM lan_seed_ballots b JOIN lan_teams t",
                [{"voting_team_id": v, "ranked_team_id": r, "rank_pos": pos}
                 for v in TEAM_IDS
                 for pos, r in enumerate([t for t in TEAM_IDS if t != v], 1)])
    fake_db.add("SELECT id, name, tag, seed FROM lan_teams WHERE seed IS NOT NULL",
                lambda p: [dict(t) for t in state["teams"].values() if t["seed"] is not None])
    fake_db.add("SELECT id, name, tag, seed FROM lan_teams WHERE",
                lambda p: [dict(t) for t in state["teams"].values()])
    fake_db.add("SELECT COUNT(*) AS c FROM lan_schedule WHERE edition=%s", {"c": 0})
    fake_db.add("SELECT COUNT(*) AS c FROM lan_bracket WHERE edition=%s", {"c": 0})
    fake_db.add("SELECT v FROM lan_settings WHERE k=%s",
                lambda p: {"v": state["settings"][p[0]]} if p[0] in state["settings"] else None)

    def execute(sql, params=None):
        flat = " ".join(sql.split())
        fake_db.writes.append((flat, params))
        if flat.startswith("UPDATE lan_teams SET seed=NULL"):
            for t in state["teams"].values():
                t["seed"] = None
        elif flat.startswith("UPDATE lan_teams SET seed=%s WHERE id=%s"):
            state["teams"][params[1]]["seed"] = params[0]
        elif flat.startswith("DELETE FROM lan_schedule"):
            state["schedule"].clear()
        elif flat.startswith("INSERT INTO lan_schedule"):
            _ed, rnd, a, b = params
            state["schedule"].append({"id": len(state["schedule"]) + 1, "round": rnd,
                                      "team_a_id": a, "team_b_id": b, "status": "pending",
                                      "score_a": None, "score_b": None, "winner_team_id": None})
        elif flat.startswith("INSERT INTO lan_settings"):
            state["settings"][params[0]] = params[1]
        elif flat.startswith("DELETE FROM lan_bracket"):
            state["bracket"].clear()
        elif flat.startswith("INSERT INTO lan_bracket"):
            state["bracket"].append(dict(zip(
                ("edition", "bracket", "mkey", "stage", "slot", "source_a", "source_b",
                 "team_a", "team_b"), params)))
        return len(fake_db.writes)

    from app import db
    monkeypatch.setattr(db, "execute", execute)
    monkeypatch.setattr(S, "get_matches", lambda ed=None: [dict(m) for m in state["schedule"]])
    state["seed_of"] = lambda tid: state["teams"][tid]["seed"]
    return state


def _seed_pairs(state):
    """The materialized draw as seed pairs, round by round."""
    rounds = {}
    for m in state["schedule"]:
        rounds.setdefault(m["round"], []).append(
            tuple(sorted((state["seed_of"](m["team_a_id"]), state["seed_of"](m["team_b_id"])))))
    return [sorted(rounds[r]) for r in sorted(rounds)]


def _set_draw(client, draw):
    return client.post("/admin/schedule/set-draw", follow_redirects=False,
                       data={"draw": draw, "n": str(N)})


def test_a_fourteen_team_weekend_end_to_end(client, event):
    # Seeding: every captain ranks the others by team id, so seeds follow strength.
    seeding.compute_and_store()
    assert [event["seed_of"](t) for t in TEAM_IDS] == list(range(1, N + 1))

    # The draw: fairest unless staff pick otherwise.
    assert S.team_count() == N and S.seeds_locked()
    assert S.active_draw_key(N) == "fairest"
    S.materialize_matches()
    played = _seed_pairs(event)
    assert played == [sorted(r) for r in S.SCHEDULE_14_FAIREST]
    _legal(played)
    games = Counter(t for m in event["schedule"] for t in (m["team_a_id"], m["team_b_id"]))
    assert set(games.values()) == {6} and len(games) == N

    # Staff switch to balanced: the setting is the fourteen-team field's own, and the draw follows.
    sign_in(client, STAFF)
    assert _set_draw(client, "balanced").status_code == 303
    assert event["settings"] == {f"active_draw_14:{edition()}": "balanced",
                                 f"seeds_from:{edition()}": "vote"}
    assert S.active_draw_key(N) == "balanced" and S.active_draw_key(12) == "locked"
    S.materialize_matches()
    switched = _seed_pairs(event)
    assert switched == [sorted(r) for r in S.SCHEDULE_14_BALANCED] and switched != played
    _legal(switched)
    assert _set_draw(client, "fairest").status_code == 303
    S.materialize_matches()
    assert _seed_pairs(event) == played

    # Saturday played out, the better seed winning every game.
    for m in event["schedule"]:
        a_better = event["seed_of"](m["team_a_id"]) < event["seed_of"](m["team_b_id"])
        m.update(status="final", score_a=2 if a_better else 1, score_b=1 if a_better else 2,
                 winner_team_id=m["team_a_id"] if a_better else m["team_b_id"])
    table = standings.compute_standings(list(event["teams"].values()), event["schedule"])
    assert [r["rank"] for r in table] == list(range(1, N + 1))
    assert all(r["played"] == 6 for r in table)

    # Sunday: the bracket seeds every ranked team exactly once.
    bracket.generate_bracket()
    assert event["settings"][f"playoff_team_count:{edition()}"] == "14"
    layout = bracket.layout_for(N)
    assert len(event["bracket"]) == len(layout["matches"])
    seeded = [int(src.split(":")[1]) for row in event["bracket"]
              for src in (row["source_a"], row["source_b"]) if src and src.startswith("seed:")]
    assert sorted(seeded) == list(range(1, N + 1))
    rank_team = {r["rank"]: r["team"]["id"] for r in table}
    for row in event["bracket"]:
        for src, team in ((row["source_a"], row["team_a"]), (row["source_b"], row["team_b"])):
            if src and src.startswith("seed:"):
                assert team == rank_team[int(src.split(":")[1])]
    playin = [r for r in event["bracket"] if r["stage"] == "PI"]
    assert len(playin) == 6 and bracket.bye_count(N) == 2


def test_a_pick_for_a_field_with_no_choice_is_refused(client, event):
    sign_in(client, STAFF)
    r = client.post("/admin/schedule/set-draw", follow_redirects=False,
                    data={"draw": "fairest", "n": "13"})
    assert r.status_code == 400 and not event["settings"]


def test_a_pick_made_at_twelve_does_not_carry_to_fourteen(event):
    event["settings"][f"active_draw:{edition()}"] = "locked"
    assert S.active_draw_key(12) == "locked"
    assert S.active_draw_key(14) == "fairest"


def test_saturday_fits_a_ninety_seat_venue(event, monkeypatch):
    from app import stations
    monkeypatch.setattr(stations, "venue_pcs", lambda: 90)
    monkeypatch.setattr(stations, "server_count", lambda: None)
    assert stations.capacity() == 7 == N // 2
    plan = S.slot_plan()
    assert all(slot == rnd for (rnd, _a, _b), slot in plan.items())
    assert S.display_timetable(plan) == S.SATURDAY_TIMETABLE


# ── the page ──────────────────────────────────────────────────────────────
@pytest.fixture
def seeds_page(client, event, monkeypatch):
    teams = {t["id"]: dict(t, seed=t["id"] - 500) for t in event["teams"].values()}
    for t in event["teams"].values():
        t["seed"] = t["id"] - 500
    monkeypatch.setattr(poll_routes, "_teams_by_id", lambda: teams)
    monkeypatch.setattr(seeding, "get_all_ballots", lambda: {t: {} for t in teams})
    monkeypatch.setattr(seeding, "poll_is_open", lambda: False)
    monkeypatch.setattr(seeding, "is_published", lambda flag: True)
    monkeypatch.setattr(seeding, "compute_seeds",
                        lambda ballots, ids: (list(ids), {t: 1.0 for t in ids}, {}))
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    monkeypatch.setattr(auth, "current_identity", lambda request: None)
    monkeypatch.setattr(S, "matches_exist", lambda: False)

    def render():
        sign_in(client, STAFF)
        r = client.get("/seeds")
        assert r.status_code == 200, r.text[:400]
        return " ".join(r.text.split())
    return render


def _sections(page):
    sos = page.split('id="sos-audit"', 1)[1].split('id="sched-decision"', 1)[0]
    panel = page.split('id="sched-decision"', 1)[1].split('</section>', 1)[0]
    return sos, panel


def test_the_page_shows_the_panel_with_fairest_active(seeds_page):
    page = seeds_page()
    assert 'id="sos-audit"' in page and 'id="sched-decision"' in page
    assert page.count('class="opt-block') == 3
    assert "Currently set to generate: <strong>Fairest draw</strong>" in page
    assert "Generated draw" in page and "Locked draw" not in page
    assert "<strong>fairest draw</strong> is the default for a field this size" in page
    assert "group stage over 6 rounds" in page
    assert '<input type="hidden" name="n" value="14">' in page
    # The public essay states the fairest draw's own figures, and only what is true of it.
    sos, _panel = _sections(page)
    assert "{:,}".format(S.draw_count(14)) in sos and "14-team" in sos
    assert "every team lands between <strong>44</strong> and <strong>46</strong>" in sos
    assert "Four of the six games between the top four seeds are played, with 1&nbsp;v&nbsp;2 in the last round" in sos
    assert "1 v 4 and 2 v 3 are left out" in sos
    assert "provably out of reach" in sos
    assert "No draw is more even than the one in use" in sos
    assert "smallest spread there is" in sos
    for false_claim in ("best it found", "All six games", "Saturday", "every one of them", "every legal draw"):
        assert false_claim not in sos, false_claim


def test_the_page_follows_a_switch_to_balanced(seeds_page, event):
    event["settings"][f"active_draw_14:{edition()}"] = "balanced"
    page = seeds_page()
    sos, _panel = _sections(page)
    assert "Currently set to generate: <strong>Balanced draw</strong>" in page
    assert "every team lands between <strong>41</strong> and <strong>50</strong>" in sos
    assert "All six games between the top four seeds are played, with 1&nbsp;v&nbsp;2 in the last round" in sos
    assert "best it found rather than a proven best" in sos
    for false_claim in ("every one of them", "for every legal draw", "No draw is more even", "left out"):
        assert false_claim not in sos, false_claim


@pytest.mark.parametrize("draw", ["locked", "balanced", "fairest"])
def test_the_essay_and_panel_carry_no_em_dash(seeds_page, event, draw):
    event["settings"][f"active_draw_14:{edition()}"] = draw
    sos, panel = _sections(seeds_page())
    for text in (sos, panel):
        assert "&mdash;" not in text and "\u2014" not in text


def test_the_generated_fourteen_claims_no_search(seeds_page, event):
    event["settings"][f"active_draw_14:{edition()}"] = "locked"
    page = seeds_page()
    sos = page.split('id="sos-audit"', 1)[1].split('id="sched-decision"', 1)[0]
    assert "between <strong>40</strong> and <strong>49</strong>" in sos
    assert "Three of the six games" in sos and "1 v 4, 2 v 3 and 3 v 4 are left out" in sos
    assert not re.search(r"search|as even as it could", sos)


def test_at_seven_rounds_the_page_uses_the_seven_round_figures(seeds_page, monkeypatch):
    monkeypatch.setattr(S, "group_rounds", lambda n, rounds=None: 7)
    page = seeds_page()
    sos, panel = _sections(page)
    assert "{:,}".format(S.draw_count(14)) in sos and "plays 7 of the other 13" in sos
    assert "average slate, <strong>52.5</strong>" in sos
    assert "every team lands between <strong>52</strong> and <strong>53</strong>" in sos
    assert "Four of the six games" in sos and "1 v 4 and 2 v 3 are left out" in sos
    assert "group stage over 7 rounds" in panel
    assert "Currently set to generate: <strong>Fairest draw</strong>" in panel


def test_the_count_of_draws_follows_a_change_of_round_count(monkeypatch):
    # Six and seven give the same count at fourteen (complements), so compare five.
    six = S.draw_count(14)
    monkeypatch.setattr(S, "group_rounds", lambda n, rounds=None: 5)
    assert S.draw_count(14) != six
