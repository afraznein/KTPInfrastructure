"""Dry run of the model entrant's picks for the website's match predictions.

Prints what the ladder would enter on each playoff series that takes
predictions. It writes nothing and calls no write endpoint: the table cannot
hold the row yet (`ktp.match_prediction.user_id` is NOT NULL and references
`auth.users`, and the model has no account).

The rule (ruled 2026-12-30 after a Season 10 backtest showed no per-map edge):
the favourite of the weekly job's prediction model, on every map. So an entry
is a sweep: the favourite wins the maps it needs to take the series. No scores.

    python model_entrant.py            # series that take predictions now
    python model_entrant.py --replay   # every completed playoff series, as it
                                       # would have been entered before kickoff

Limits of --replay: it uses today's registered rosters, not the rosters as
they stood on the day, and it scores the series winner only, not each map.
"""
from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone

import ladder as L

MIN_ROSTER = 4          # the weekly job skips a match with a thinner side
OPEN_SEASON = ("live", "playoffs")


def takes_predictions(m: dict, season_state: str | None, now: datetime) -> bool:
    """The refusal arms of `ktp.prediction_submit` that public data can show.

    The one it cannot see: a match whose picks were already revealed stays
    closed for good. A writer hits that refusal on the server instead.
    """
    return (season_state in OPEN_SEASON
            and m.get("bracket_round") is not None
            and m.get("home_season_team_id") is not None
            and m.get("away_season_team_id") is not None
            and m.get("status") == "scheduled"
            and bool(m.get("scheduled_at"))
            and now < datetime.fromisoformat(m["scheduled_at"]))


def entry(m: dict, p_home: float) -> dict:
    """The rows the model would enter: its favourite on each map it needs."""
    needed = (m.get("series_length") or 3) // 2 + 1   # NULL is a best of three, as on the site
    side = L.called_side(p_home)
    # ponytail: an exact 50% goes to the home side (the higher seed). Not ruled;
    # the model must enter every series, so it cannot abstain.
    team = m["away_season_team_id"] if side == 0.0 else m["home_season_team_id"]
    return dict(match_id=m["id"], p_home=round(p_home, 4), tie=side is None,
                pick_season_team_id=team,
                maps=[dict(map_number=i + 1, winner_season_team_id=team) for i in range(needed)])


def forecast(model, m: dict, rosters: dict) -> float | None:
    """Home win probability from the registered rosters, or None if a side is too thin."""
    home = rosters.get(m["home_season_team_id"]) or ()
    away = rosters.get(m["away_season_team_id"]) or ()
    if len(home) < MIN_ROSTER or len(away) < MIN_ROSTER:
        return None
    return model.predict(sorted(home), sorted(away))


def walk_forward(matches: list[dict], fixtures: dict, rosters: dict, model) -> list[dict]:
    """Apply every completed match in order. Before each playoff series, record
    the entry the model would have made from registered rosters, and beside it
    the lean from who actually played (what the weekly digest scores)."""
    out = []
    for m in matches:
        fx = fixtures.get(int(str(m["match_id"]).rsplit("-", 1)[-1]))
        if fx and fx.get("bracket_round") is not None:
            p = forecast(model, fx, rosters)
            if p is not None:
                e = entry(fx, p)
                home_won = m["y"] == 1.0
                out.append(dict(e, when=m["when"], home=m["home_team"], away=m["away_team"],
                                home_won=home_won,
                                right=(e["pick_season_team_id"] == fx["home_season_team_id"]) == home_won,
                                bound_side=L.called_side(model.predict(m["t1"], m["t2"]))))
        model.update(m["t1"], m["t2"], m["y"], shares=m.get("shares"))
    return out


def main():
    import run_weekly as W   # here, not at the top: it pulls in the whole weekly job
    from website_rest import fetch

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--key", default=os.environ.get("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"))
    ap.add_argument("--replay", action="store_true",
                    help="show the entry for every completed playoff series instead")
    args = ap.parse_args()
    if not args.key:
        raise SystemExit("No key. Pass --key or set NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY.")

    matches, info = W.build_league_matches(args.key)
    # Same weighting the weekly job publishes with (mmr-weekly.yml passes --use-performance).
    W.apply_performance(args.key, matches, info.get("bindings") or {}, W.PF.DEFAULT_STRENGTH)
    fixtures = {m["id"]: m for m in fetch(
        args.key, "match", "id,season_id,home_season_team_id,away_season_team_id,scheduled_at,"
                           "status,series_length,bracket_round", order="scheduled_at,id")}
    state = {s["id"]: s["state"] for s in fetch(args.key, "season", "id,state", order="id")}
    team_of = {t["id"]: t["team_id"] for t in fetch(args.key, "season_team", "id,team_id", order="id")}
    names = {t["id"]: t["name"] for t in fetch(args.key, "team", "id,name", order="id")}
    name = lambda st: names.get(team_of.get(st), f"season_team {st}")  # noqa: E731

    model = L.prediction_model()
    replayed = walk_forward(matches, fixtures, info["rosters"], model)
    last = matches[-1]["when"][:10] if matches else "none"
    print(f"\nmodel: {W.PREDICTION_MODEL}; {len(matches)} completed matches applied, last {last}")
    print("DRY RUN: nothing is written.\n")

    if args.replay:
        for r in replayed:
            pick = name(r["pick_season_team_id"])
            print(f"{r['when'][:10]}  {r['home']} v {r['away']}: {pick} "
                  f"{len(r['maps'])}-0 (p_home {r['p_home']}{', tie' if r['tie'] else ''}) "
                  f"{'right' if r['right'] else 'WRONG'}")
        n = len(replayed)
        leaned = [r for r in replayed if r["bound_side"] is not None]
        bound_right = sum((r["bound_side"] == 1.0) == r["home_won"] for r in leaned)
        differ = sum(r["bound_side"] is not None
                     and (r["bound_side"] == 1.0) != (r["pick_season_team_id"] == fixtures[r["match_id"]]["home_season_team_id"])
                     for r in replayed)
        print(f"\nseries winner called from registered rosters: {sum(r['right'] for r in replayed)} of {n}"
              f" ({sum(r['tie'] for r in replayed)} tie(s) given to the home side)")
        print(f"series winner called from who played (weekly digest's lean): {bound_right} of {len(leaned)}"
              f"; the two disagree on {differ}")
        return

    now = datetime.now(timezone.utc)
    open_now = [m for m in fixtures.values() if takes_predictions(m, state.get(m["season_id"]), now)]
    print(f"{len(open_now)} series take predictions now")
    for m in sorted(open_now, key=lambda m: (m["scheduled_at"], m["id"])):
        p = forecast(model, m, info["rosters"])
        label = f"match {m['id']}  {m['scheduled_at']}  {name(m['home_season_team_id'])} v {name(m['away_season_team_id'])}"
        if p is None:
            print(f"{label}: NO ENTRY, a registered roster has fewer than {MIN_ROSTER} players")
            continue
        e = entry(m, p)
        print(f"{label}: {name(e['pick_season_team_id'])} {len(e['maps'])}-0 "
              f"(p_home {e['p_home']}{', tie' if e['tie'] else ''})")
        for row in e["maps"]:
            print(f"    map {row['map_number']}: winner_season_team_id {row['winner_season_team_id']}, no score")


if __name__ == "__main__":
    main()
