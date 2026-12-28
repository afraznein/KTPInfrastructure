"""The Seeds page's strength-of-schedule essay and draw panel state the numbers
of the field actually being seeded, not the ten-team field they were written for."""
import pytest

from app import auth, seeding
from app import schedule as S
from app.routes import poll_routes

from conftest import sign_in


def _legal(rounds, n):
    pairs = [tuple(sorted(p)) for rnd in rounds for p in rnd]
    assert len(pairs) == len(set(pairs)), "a rematch"
    for i, rnd in enumerate(rounds, 1):
        seen = [x for p in rnd for x in p]
        assert sorted(seen) == list(range(1, n + 1)), f"round {i} is not a full round"
        if i <= 3:
            assert not any(a <= 4 and b <= 4 for a, b in rnd), "top four meet before Round 4"
        if (1, 2) in [tuple(sorted(p)) for p in rnd]:
            assert i == len(rounds), "1 v 2 is not the closer"


# ── the arithmetic ────────────────────────────────────────────────────────
def test_the_draw_count_matches_known_values():
    assert S.draw_count(8) == 105               # the complement is one perfect matching: 7 x 5 x 3
    assert S.draw_count(10) == 11_180_820       # the figure the ten-team essay carried
    assert S.draw_count(12) == 2_977_635_137_862


@pytest.mark.parametrize("n", sorted(S.DRAW_OPTIONS))
def test_every_searched_draw_is_legal(n):
    for rounds in S.DRAW_OPTIONS[n].values():
        _legal(rounds, n)


def test_the_twelve_team_draws_score_as_their_labels_say():
    st = {k: S._draw_stats(r, 12) for k, r in S.DRAW_OPTIONS[12].items()}
    assert (st["locked"]["min"], st["locked"]["max"], st["locked"]["top4_clashes"]) == (34, 45, 4)
    assert st["balanced"]["variance"] == pytest.approx(35 / 6) and st["balanced"]["top4_clashes"] == 6
    assert st["fairest"]["variance"] == 0 and st["fairest"]["min"] == st["fairest"]["max"] == 39
    assert st["fairest"]["top4_missing"] == ["1 v 4", "2 v 3"]
    assert all(s["has_1v2"] for s in st.values())


def test_the_ten_team_draws_are_unchanged():
    st = {k: S._draw_stats(r, 10) for k, r in S.DRAW_OPTIONS[10].items()}
    assert [round(st[k]["variance"], 2) for k in ("locked", "balanced", "fairest")] == [6.6, 5.8, 1.2]


def test_the_scale_and_mean_follow_the_field():
    assert S._sos_domain(10) == (21, 45)
    assert S._sos_domain(12) == (21, 57)


def test_whether_an_even_field_is_possible():
    assert S.even_slates_possible(10) is False     # parity: five odd seeds, odd mean
    assert S.even_slates_possible(14) is False
    assert S.even_slates_possible(12) is True      # the fairest twelve-team draw is one
    assert S.even_slates_possible(16) is None      # not worked out, so the page says nothing


def _even_draw_exists(n, forced):
    """Exact search: a draw where every slate equals the mean, with `forced` pairs in."""
    k = S.group_rounds(n)
    target = k * (n + 1) // 2
    order = [(a, b) for a in range(1, n + 1) for b in range(a + 1, n + 1)]
    pos = {p: i for i, p in enumerate(order)}
    deg, tot = [0] * (n + 1), [0] * (n + 1)

    def ok(v, idx):
        need, rem = k - deg[v], target - tot[v]
        if need < 0 or rem < 0:
            return False
        c = sorted(u for u in range(1, n + 1) if u != v and pos[(min(u, v), max(u, v))] >= idx)
        if need == 0:
            return rem == 0
        return len(c) >= need and sum(c[:need]) <= rem <= sum(c[-need:])

    def go(idx):
        if idx == len(order):
            return True
        a, b = order[idx]
        for val in ((1,) if (a, b) in forced else (1, 0)):
            deg[a] += val; deg[b] += val; tot[a] += b * val; tot[b] += a * val
            if ok(a, idx + 1) and ok(b, idx + 1) and go(idx + 1):
                return True
            deg[a] -= val; deg[b] -= val; tot[a] -= b * val; tot[b] -= a * val
        return False

    return go(0)


def test_keeping_every_top_four_game_rules_out_an_even_twelve():
    assert _even_draw_exists(12, set())                    # control: one exists unforced
    assert not _even_draw_exists(12, set(S.TOP4_PAIRS))
    assert not _even_draw_exists(10, set())                # the parity proof, by search


# ── the page ──────────────────────────────────────────────────────────────
@pytest.fixture
def seeds_page(client, fake_db, monkeypatch):
    """The Seeds page with an n-team field, seeds locked and published, as staff."""
    fake_db.add("FROM lan_settings", None)
    def render(n, draw="locked"):
        teams = {100 + s: {"id": 100 + s, "name": f"Team {s}", "tag": f"T{s}", "seed": s}
                 for s in range(1, n + 1)}
        monkeypatch.setattr(poll_routes, "_teams_by_id", lambda: teams)
        monkeypatch.setattr(seeding, "get_all_ballots", lambda: {100 + s: {} for s in range(1, n + 1)})
        monkeypatch.setattr(seeding, "poll_is_open", lambda: False)
        monkeypatch.setattr(seeding, "is_published", lambda flag: True)
        monkeypatch.setattr(seeding, "compute_seeds",
                            lambda ballots, ids: (list(ids), {t: 1.0 for t in ids}, {}))
        monkeypatch.setattr(auth, "is_admin", lambda request: True)
        monkeypatch.setattr(auth, "current_identity", lambda request: None)
        monkeypatch.setattr(S, "team_count", lambda scheduled=True: n)
        monkeypatch.setattr(S, "seed_map", lambda scheduled=True: {t["seed"]: t for t in teams.values()})
        monkeypatch.setattr(S, "active_draw_key", lambda n: draw)
        monkeypatch.setattr(S, "matches_exist", lambda: False)
        sign_in(client, 999999999999999999)
        r = client.get("/seeds")
        assert r.status_code == 200, r.text[:400]
        return r.text
    return render


def test_a_twelve_team_field_gets_twelve_team_numbers(seeds_page):
    page = seeds_page(12)
    assert 'id="sos-audit"' in page and 'id="sched-decision"' in page
    assert "2,977,635,137,862" in page and "12-team" in page
    for stale in ("11,180,820", "ten-team", "other nine", "Six opponents", "Mean 33", "Command"):
        assert stale not in page, stale
    assert "every slate exactly\n        39, but not while keeping every top-four game" in page.replace("\r\n", "\n")
    assert "Mean 39.0" in page and "21&ndash;57" in page
    assert page.count('class="opt-block') == 3


def test_the_fairest_twelve_reads_as_one_number(seeds_page):
    page = seeds_page(12, draw="fairest")
    assert "every team's slate is exactly <strong>39</strong>" in page


def test_a_ten_team_field_keeps_its_figures(seeds_page):
    page = seeds_page(10)
    assert "11,180,820" in page and "10-team" in page and "Mean 33.0" in page
    assert "provably out of reach" in page


def test_an_unsearched_even_field_claims_no_search(seeds_page):
    page = seeds_page(16)
    assert 'id="sos-audit"' in page and 'id="sched-decision"' not in page
    assert "{:,}".format(S.draw_count(16)) in page
    assert "searched" not in page and "perfectly even" not in page


@pytest.mark.parametrize("n", [11, 13])
def test_an_odd_field_shows_no_slate_sums(seeds_page, n):
    page = seeds_page(n)
    assert 'id="sos-audit"' not in page and 'id="sched-decision"' not in page
