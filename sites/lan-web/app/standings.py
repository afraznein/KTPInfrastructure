"""Group-stage standings with the tiebreak ladder.

Order: wins -> head-to-head (within the tied group) -> Buchholz (sum of
opponents' wins) -> score differential -> seed. Pure function over team
rows + final match rows; unit-tested.

A forfeit or no-show (final, a winner, no score) is a win and a loss like any
other for the record, head-to-head and Buchholz, and adds nothing to either
side's differential."""
from __future__ import annotations

from fractions import Fraction
from itertools import groupby

TIEBREAKS = ("head-to-head", "Buchholz", "differential", "seed")


def compute_standings(teams: list[dict], matches: list[dict]) -> list[dict]:
    by_id = {t["id"]: t for t in teams}
    stat = {
        t["id"]: {"team": t, "played": 0, "wins": 0, "losses": 0, "draws": 0,
                  "pf": 0, "pa": 0, "opps": [], "results": {}, "forfeit_wins": 0}
        for t in teams
    }

    for m in matches:
        if m.get("status") != "final":
            continue
        a, b = m["team_a_id"], m["team_b_id"]
        if a not in stat or b not in stat:
            continue
        sta, stb = stat[a], stat[b]
        if m.get("score_a") is None or m.get("score_b") is None:
            won = m.get("winner_team_id")
            if won not in (a, b):
                continue
            lost = b if won == a else a
            sta["played"] += 1; stb["played"] += 1
            sta["opps"].append(b); stb["opps"].append(a)
            stat[won]["wins"] += 1; stat[lost]["losses"] += 1
            stat[won]["results"][lost] = "W"; stat[lost]["results"][won] = "L"
            stat[won]["forfeit_wins"] += 1
            continue
        sa, sb = m["score_a"], m["score_b"]
        sta["played"] += 1; stb["played"] += 1
        sta["pf"] += sa; sta["pa"] += sb
        stb["pf"] += sb; stb["pa"] += sa
        sta["opps"].append(b); stb["opps"].append(a)
        if sa > sb:
            sta["wins"] += 1; stb["losses"] += 1
            sta["results"][b] = "W"; stb["results"][a] = "L"
        elif sb > sa:
            stb["wins"] += 1; sta["losses"] += 1
            stb["results"][a] = "W"; sta["results"][b] = "L"
        else:
            sta["draws"] += 1; stb["draws"] += 1
            sta["results"][b] = "D"; stb["results"][a] = "D"

    for s in stat.values():
        s["diff"] = s["pf"] - s["pa"]
        s["buchholz"] = sum(stat[o]["wins"] for o in s["opps"] if o in stat)

    def seed_key(tid: int) -> int:
        sd = by_id[tid].get("seed")
        return sd if sd is not None else 999

    # Primary key is win % (exact via Fraction), so an odd field where some teams
    # play an extra group game isn't skewed by raw win count. With equal games
    # (10/12 teams) this is identical to ordering by wins.
    def win_pct(tid: int) -> Fraction:
        p = stat[tid]["played"]
        return Fraction(stat[tid]["wins"], p) if p else Fraction(0)

    ordered: list[int] = []
    over: dict[int, dict] = {}  # team -> the tied team right below it, and what split them
    ids_by_pct = sorted((t["id"] for t in teams), key=lambda t: -win_pct(t))
    for _pct, grp in groupby(ids_by_pct, key=win_pct):
        g = list(grp)
        if len(g) > 1:
            # g reads as EMPTY inside its own .sort() (CPython's mutation guard),
            # so the tied group must be snapshotted or head-to-head always scores 0.
            members = list(g)
            def h2h(tid, group=members):  # wins against others in this tied group
                return sum(1 for o in group if o != tid and stat[tid]["results"].get(o) == "W")
            def ladder(tid):
                return (-h2h(tid), -stat[tid]["buchholz"], -stat[tid]["diff"], seed_key(tid))
            g.sort(key=ladder)
            for hi, lo in zip(g, g[1:]):
                split = next((on for on, x, y in zip(TIEBREAKS, ladder(hi), ladder(lo)) if x != y), None)
                if split and stat[hi]["played"] and stat[lo]["played"]:
                    over[hi] = {"team": by_id[lo], "on": split}
        ordered.extend(g)

    return [dict(rank=i + 1, over=over.get(tid), **stat[tid]) for i, tid in enumerate(ordered)]
