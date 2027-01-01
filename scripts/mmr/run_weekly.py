"""Weekly MMR update: predict, score the predictions, update ratings, report.

Runs the whole loop the user described: take each newly-completed league
match, compute each side's strength from its players' current ratings,
predict the winner BEFORE looking at the result, then compare against what
actually happened and update every player's rating accordingly. Over weeks
this is what makes the rating converge.

Two ladders run over the same results. OpenSkill produces the ratings that
are published. An Elo produces the predictions, their scores and the upsets,
because it calls results better.

Everything it needs is public website data (anon key): official results from
ktp.match, rosters from season_team_member, divisions from division. No
game-server credentials -- which is what makes running this in CI practical.
Richer performance-weighted updates (KTPR v2 components) need game-server
data and stay a separate, later step.

Outputs, all written next to this script:
  ratings_current.json   -- ratings after this run (the operative set)
  weekly_digest.md       -- human-readable report for the week (run artifact only)
  weekly_issue.md        -- the same report without per-player lines, for the
                            public issue
  weekly_summary.json    -- machine-readable, for the CI job to open an issue

Deliberately recomputes the whole ladder from scratch every run rather than
incrementally updating a stored state: the corpus is small, ratings are
path-dependent, and a full deterministic replay means a bad week can never
silently corrupt the running state -- rerun and you get the same answer.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import ladder as L
import match_binding as MB
import performance as PF
import dossier as DOSSIER
import ktpr_bands as KB
import mmr_payload as MMRP
import website_rest as WR

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # scripts/
import stat_baselines as SB  # noqa: E402

HERE = Path(__file__).parent
DATA = HERE / "data"
STEAM64_BASE = 76561197960265728
CONFIDENT_MISS = 0.70  # same threshold as phase3_lite.py


fetch = WR.fetch


REPORT_CHUNK = 10


def report_id_chunks(ids) -> list[list[str]]:
    ordered = sorted(ids)
    return [ordered[i:i + REPORT_CHUNK] for i in range(0, len(ordered), REPORT_CHUNK)]


def steam64_to_hlstats(steam_id64: str) -> str:
    n = int(steam_id64) - STEAM64_BASE
    return f"{n % 2}:{n // 2}"


def load_bridge() -> dict[str, int] | None:
    """steam "authserver:accountid" -> hlstatsx player_id, if the local file
    from the game server is present. Optional on purpose: in CI it is absent,
    and the ladder keys on the website's own player_id instead. That keeps
    Steam IDs out of the repo entirely and keeps the scheduled job dependent
    on nothing but public website data. Locally the bridge is used so ratings
    line up with the S9 research corpus, which is keyed on hlstatsx ids."""
    path = DATA / "hlstats_player_unique_ids.tsv"
    if not path.exists():
        return None
    bridge = {}
    for line in open(path, encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 2 and parts[1] != "uniqueId":
            bridge[parts[1]] = int(parts[0])
    return bridge


def actual_participants(key: str, fixtures, rosters):
    """{fixture_id: binding} for fixtures whose game match can be identified.

    The ladder needs who PLAYED, not who is registered. See match_binding for
    why that distinction is the difference between a player rating and a team
    rating. Only website player ids are usable here (game_match_player carries
    those), so this runs on the CI identity path.
    """
    completed = [f for f in fixtures if f.get("home_score") is not None]
    if not completed:
        return {}
    earliest = min(f["scheduled_at"] for f in completed if f.get("scheduled_at"))
    window_start = str(earliest)[:10]
    games = fetch(key, "game_match", "id,game_match_id,started_at,map_name,player_count",
                  f"&started_at=gte.{window_start}", order="started_at,id")
    if not games:
        return {}
    ids = ",".join(str(g["id"]) for g in games)
    people = fetch(key, "game_match_player",
                   "game_match_id,player_id,game_team,player_name",
                   f"&game_match_id=in.({ids})", order="game_match_id,id")
    by_game = defaultdict(list)
    for row in people:
        by_game[row["game_match_id"]].append(row)
    bound, unbound = MB.bind(completed, games, by_game, rosters)
    for miss in unbound:
        print(f"  fixture {miss['fixture_id']}: {miss['reason']} "
              f"-- falling back to the registered roster")
    return bound


def performance_scores(key: str, bindings) -> dict:
    """{fixture_id: {player_id: blended z-score}} from the match reports.

    Only fixtures already bound to a game match can be looked up, since the
    report is keyed by the game match id. A fixture with no report, or a
    report whose KTPR block is unavailable, simply yields nothing and that
    match falls back to an even split -- never to zeros, which would read as
    "everyone played badly".

    Report player names are website ALIASES, so the join is
    alias -> ktp.player.id. Verified on real S10 data: joining instead on
    game_match_player.player_name (the in-game name, clan tag and all) hits
    0 of 12; joining on alias hits 12 of 12.
    """
    if not bindings:
        return {}
    alias_to_id = {}
    for row in fetch(key, "player", "id,alias", order="id"):
        alias = PF.normalize_name(row.get("alias"))
        if alias and alias not in alias_to_id:   # ambiguous alias -> resolve to nobody
            alias_to_id[alias] = row["id"]
        elif alias:
            alias_to_id[alias] = None
    wanted = {b["game_match_id"] for b in bindings.values() if b.get("game_match_id")}
    if not wanted:
        return {}
    latest = {}
    for chunk in report_id_chunks(wanted):
        quoted = ",".join(f'"{m}"' for m in chunk)
        # Only the ratings block, not the whole payload, and a few matches per request:
        # the extraction still reads each full payload, so one request for the season
        # hits PostgREST's statement timeout (HTTP 500 57014) as the season grows.
        reports = fetch(key, "match_report", "match_id,revision,ratings:payload->ratings",
                        f"&match_id=in.({quoted})", order="revision,id")
        latest.update({r["match_id"]: r for r in reports})   # ordered by revision, last wins
    out = {}
    for fixture_id, binding in bindings.items():
        report = latest.get(binding.get("game_match_id"))
        if not report:
            continue
        by_alias = PF.components_by_alias({"ratings": report.get("ratings")})
        scores = PF.player_scores(by_alias, PF.ktpr_blend())
        by_id = {alias_to_id[a]: z for a, z in scores.items()
                 if alias_to_id.get(a) is not None}
        if by_id:
            out[fixture_id] = by_id
    return out


def division_reports(key: str, season: dict) -> tuple[list[dict], int]:
    """One season's published reports, each with its division, and the newest
    report schema among them.

    Read here and not on the report host because the division is a property
    of the fixture, which only the website holds. Every game linked to a
    fixture of the season counts, so a series contributes each of its maps.
    """
    division_of = {}
    for link in fetch(key, "match_game_link",
                      "id,match:match_id(season_id,division:division_id(name)),"
                      "game:game_match_id(game_match_id)", order="id"):
        match, game = link.get("match") or {}, link.get("game") or {}
        name = (match.get("division") or {}).get("name")
        if match.get("season_id") == season["id"] and name and game.get("game_match_id"):
            division_of[game["game_match_id"]] = name
    latest = {}
    for chunk in report_id_chunks(division_of):
        quoted = ",".join(f'"{m}"' for m in chunk)
        # A few matches per request, for the reason performance_scores gives.
        for r in fetch(key, "match_report",
                       "id,match_id,started_at,report_schema_version,revision,"
                       "players:payload->players,"
                       "classes:payload->player_classes->rows,"
                       "ktpr:payload->ratings->ktpr_v2",
                       f"&match_id=in.({quoted})",
                       order="report_schema_version,revision,id"):
            latest[r["match_id"]] = r      # the site's pick: newest schema, then revision
    reports = [{"division": division_of[m], "started_at": r.get("started_at"),
                "players": r.get("players"),
                "player_classes": {"rows": r.get("classes")}, "ktpr": r.get("ktpr")}
               for m, r in sorted(latest.items())]
    return reports, max((r["report_schema_version"] for r in latest.values()), default=0)


def confident_calls(rows):
    """(calls, misses): rows called at more than CONFIDENT_MISS, and those of them that were wrong.

    The misses are the upsets. They are counted against the calls and not the
    matches: a model that never reaches the threshold has no upsets by
    construction, and a bare 0 cannot tell that from a model that was right.
    """
    calls = [r for r in rows if max(r["p_home"], 1 - r["p_home"]) > CONFIDENT_MISS]
    return calls, [r for r in calls if abs(r["p_home"] - r["y"]) > CONFIDENT_MISS]


def upset_dossiers(key, upsets, bindings, matches):
    """Markdown explaining each confident miss in terms of who played how.

    Built for reporting regardless of whether performance weighting is
    enabled: explaining a miss is useful even when the rating is not yet
    using that signal. Degrades to nothing if the reports are unavailable.
    """
    if not upsets or not bindings:
        return []
    try:
        scores_by_fixture = performance_scores(key, bindings)
        names = {row["id"]: row.get("alias") for row in fetch(key, "player", "id,alias", order="id")}
    except RuntimeError as exc:      # reporting must never break the run
        print(f"  dossiers unavailable: {exc}")
        return []
    # The digest rows carry no rosters -- only the source matches do -- so
    # rejoin by match_id rather than widening every row with two player lists.
    rosters = {m["match_id"]: m for m in matches}
    built = []
    for row in upsets:
        source = rosters.get(row["match_id"])
        if not source:
            continue
        fixture_id = int(str(row["match_id"]).rsplit("-", 1)[-1])
        context = {**row, "t1": source["t1"], "t2": source["t2"]}
        d = DOSSIER.build(context, scores_by_fixture.get(fixture_id) or {}, names)
        if d:
            built.append(d)
    return DOSSIER.render(built)


DOSSIERS_ELSEWHERE = ("Per-player notes on these upsets are in this run's `mmr-weekly` "
                      "artifact, not in this public issue.")


def public_body(digest, dossier_span):
    """The digest minus the per-player dossier lines at digest[start:end]."""
    start, end = dossier_span
    if start == end:
        return list(digest)
    return digest[:start] + ["", DOSSIERS_ELSEWHERE] + digest[end:]


def apply_performance(key, matches, bindings, strength):
    """Attach per-player shares to each match that has a usable report.

    Returns how many matches were actually split, so the digest can say what
    fraction of the week was split by performance rather than evenly -- a
    number that silently drops to zero if the report pipeline stalls is exactly
    the kind of thing that should be visible, not assumed. A match whose shares
    all came out equal is an even split and is not counted.
    """
    scores_by_fixture = performance_scores(key, bindings)
    applied = 0
    for m in matches:
        fixture_id = int(str(m["match_id"]).rsplit("-", 1)[-1])
        scores = scores_by_fixture.get(fixture_id)
        if not scores:
            continue
        home, away = PF.match_shares(m["t1"], m["t2"], scores, strength)
        m["shares"] = {**home, **away}
        applied += len({round(s, 6) for s in m["shares"].values()}) > 1
    return applied


def build_league_matches(key: str) -> tuple[list[dict], dict]:
    """Completed league matches with both scores, newest last."""
    bridge = load_bridge()
    # identity merges are keyed on hlstatsx ids, so they only apply on the
    # local path; in CI (website ids) there is nothing to merge against.
    merges = L.load_identity_merges() if bridge is not None else {}
    matches_raw = fetch(key, "match", "id,season_id,week_id,division_id,home_season_team_id,"
                                       "away_season_team_id,scheduled_at,status,home_score,away_score,"
                                       "winner_season_team_id", order="scheduled_at,id")
    season_teams = {t["id"]: t for t in fetch(key, "season_team", "id,season_id,team_id,division_id,status", order="id")}
    teams = {t["id"]: t["name"] for t in fetch(key, "team", "id,name", order="id")}
    divisions = {d["id"]: d["name"] for d in fetch(key, "division", "id,name,season_id", order="id")}
    steam_by_pid = {p["player_id"]: p["steam_id64"]
                    for p in fetch(key, "player_steam", "player_id,steam_id64,status", order="id")
                    if p["status"] == "current"}

    rosters = defaultdict(set)
    # Division per player, for the seeding prior. Built HERE, in the same loop,
    # deliberately: the resolved pid differs between the CI path (website ids)
    # and the local path (hlstatsx ids via the bridge), and a label keyed in the
    # wrong space silently matches nobody. division_history.py cannot serve this
    # -- it keys on hlstatsx ids and needs the data server's identity bridge,
    # which CI does not have.
    div_by_pid, div_season = {}, {}
    for row in fetch(key, "season_team_member", "season_team_id,player_id,left_at", order="id"):
        if row.get("left_at"):
            continue
        st = season_teams.get(row["season_team_id"]) or {}
        dname = divisions.get(st.get("division_id"))
        season = st.get("season_id") or 0
        if bridge is None:
            # CI path: key on the website's own player_id, no Steam ID needed.
            pid = row["player_id"]
            rosters[row["season_team_id"]].add(pid)
        else:
            steam64 = steam_by_pid.get(row["player_id"])
            if not steam64:
                continue
            pid = bridge.get(steam64_to_hlstats(steam64))
            if pid is None:
                continue
            pid = merges.get(pid, pid)
            rosters[row["season_team_id"]].add(pid)
        # Most recent season wins: a promoted player is seeded where they play
        # now, not where they came from.
        if dname and season >= div_season.get(pid, -1):
            div_by_pid[pid], div_season[pid] = dname, season

    # Who ACTUALLY played, where we can establish it. Falls back to the
    # registered roster per fixture, which is recorded so the digest can say
    # how much of the week was rated on real participation.
    played = actual_participants(key, matches_raw, rosters) if bridge is None else {}

    out, pending, used_actual, ringer_appearances = [], 0, 0, 0
    for m in matches_raw:
        if m["home_score"] is None or m["away_score"] is None or m["home_score"] == m["away_score"]:
            pending += 1
            continue
        binding = played.get(m["id"])
        if binding:
            home, away = set(binding["home_players"]), set(binding["away_players"])
            used_actual += 1
            ringer_appearances += len(binding.get("ringers", []))
        else:
            home = rosters.get(m["home_season_team_id"], set())
            away = rosters.get(m["away_season_team_id"], set())
        if len(home) < 4 or len(away) < 4:
            continue
        st_home = season_teams.get(m["home_season_team_id"], {})
        st_away = season_teams.get(m["away_season_team_id"], {})
        out.append(dict(
            match_id=f"league-{m['id']}", when=m["scheduled_at"] or "",
            map=divisions.get(m["division_id"], "?"),
            home_team=teams.get(st_home.get("team_id"), "?"),
            away_team=teams.get(st_away.get("team_id"), "?"),
            division=divisions.get(m["division_id"], "?"),
            t1=sorted(home), t2=sorted(away),
            y=1.0 if m["home_score"] > m["away_score"] else 0.0,
            margin=abs(m["home_score"] - m["away_score"]),
            home_score=m["home_score"], away_score=m["away_score"],
            actual_roster=bool(binding),
            shares=None,   # filled in by apply_performance() when enabled
            # Recorded but excluded from t1/t2 -- see match_binding._ringers.
            # Kept on the row, not just the aggregate count, so a specific
            # match's ringer(s) can be traced back from the digest/summary.
            ringers=sorted(binding.get("ringers", [])) if binding else [],
        ))
    out.sort(key=lambda m: m["when"])
    return out, dict(pending=pending, total_scheduled=len(matches_raw),
                     rated_on_actual_participants=used_actual, bindings=played,
                     ringer_appearances=ringer_appearances,
                     division_labels=div_by_pid,
                     # Registered rosters by season_team id, in the id space the ladder
                     # rated on. model_entrant.py forecasts unplayed series from these.
                     rosters=rosters)


def season_rosters(key: str, season_number: int):
    """(rosters, current_division, division_sizes) for one season.

    Shared with seeding_report.py so both read rosters the same way -- a
    second loader would be a second set of filter decisions to keep in step.
    Player keys match whatever run_weekly rated on (website player ids in CI,
    hlstatsx ids locally when the Steam bridge is present).
    """
    bridge = load_bridge()
    merges = L.load_identity_merges() if bridge is not None else {}
    seasons = {s["id"]: s["number"] for s in fetch(key, "season", "id,number", order="id")}
    season_ids = [sid for sid, num in seasons.items() if num == season_number]
    if not season_ids:
        return {}, {}, []
    sid = season_ids[0]

    divisions = {d["id"]: d["name"] for d in fetch(key, "division", "id,name,season_id", order="id")
                 if d["season_id"] == sid}
    teams = {t["id"]: t["name"] for t in fetch(key, "team", "id,name", order="id")}
    steam_by_pid = {p["player_id"]: p["steam_id64"]
                    for p in fetch(key, "player_steam", "player_id,steam_id64,status", order="id")
                    if p["status"] == "current"}
    season_teams = {t["id"]: t for t in fetch(key, "season_team", "id,season_id,team_id,division_id,status", order="id")
                    if t["season_id"] == sid}

    rosters, current = defaultdict(list), {}
    for row in fetch(key, "season_team_member", "season_team_id,player_id,left_at", order="id"):
        st = season_teams.get(row["season_team_id"])
        if not st or row.get("left_at"):
            continue
        name = teams.get(st["team_id"], f"team-{st['team_id']}")
        current[name] = divisions.get(st["division_id"])
        if bridge is None:
            rosters[name].append(row["player_id"])
            continue
        steam64 = steam_by_pid.get(row["player_id"])
        if not steam64:
            continue
        pid = bridge.get(steam64_to_hlstats(steam64))
        if pid is not None:
            rosters[name].append(merges.get(pid, pid))

    counts = Counter(d for d in current.values() if d)
    # Order divisions strongest-first; the league's own tier order is not in
    # this payload, so fall back to the conventional Gold/Silver/Bronze.
    rank = {"Gold": 0, "Silver": 1, "Bronze": 2}
    sizes = sorted(counts.items(), key=lambda kv: rank.get(kv[0], 99))
    return dict(rosters), current, sizes


def load_division_offsets():
    """division -> mu offset, from the committed `division_offsets.json`.

    Fitted by `division_fit.py` on the data server, because the offsets are
    measured on 12-mans and CI sees only official website results. Returns {}
    when the file is absent, which disables seeding for that run rather than
    failing it -- the file is committed, so absence means someone is running
    from a tree that predates it, not that the season is misconfigured.

    The LABELS are not read here: they come from build_league_matches, which
    resolves them into whichever player-id space the ladder is using.
    """
    path = HERE / "division_offsets.json"
    if not path.exists():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {k: v["mu_offset"] for k, v in doc.get("divisions", {}).items()
            if v.get("mu_offset")}


def run(matches, model_factory, division_seed=None):
    """Predict each match before applying it, then update. Returns per-match
    rows and the metrics over all predictions made.

    `division_seed` is (labels, offsets) and seeds starting mu BEFORE any match
    is applied, so the prior is in place for the first prediction rather than
    arriving after the pool has already drifted.
    """
    model = model_factory()
    if division_seed:
        labels, offsets = division_seed
        model.seed_from_divisions(labels, offsets)
        print(f"division seeding ON: {len(labels)} players labelled, offsets {offsets}")
    rows, preds, ys = [], [], []
    for m in matches:
        p = model.predict(m["t1"], m["t2"])
        # The lean survives damping; the confidence does not. Scoring uses the
        # damped value (it is what we actually claim); the per-match row reads
        # the lean. An exact 50% is a call for neither side in both.
        raw = model.predict_raw(m["t1"], m["t2"]) if hasattr(model, "predict_raw") else p
        evidence = model.evidence(m["t1"], m["t2"]) if hasattr(model, "evidence") else None
        side = L.called_side(raw)
        rows.append(dict(match_id=m["match_id"], when=m["when"], home=m["home_team"], away=m["away_team"],
                          division=m["division"], p_home=round(p, 3), p_raw=round(raw, 3),
                          evidence=round(evidence, 2) if evidence is not None else None,
                          y=m["y"], home_score=m["home_score"], away_score=m["away_score"],
                          lean=None if side is None else m["home_team"] if side else m["away_team"],
                          correct=None if side is None else side == m["y"], margin=m["margin"]))
        preds.append(p)
        ys.append(m["y"])
        model.update(m["t1"], m["t2"], m["y"], shares=m.get("shares"))
    return model, rows, (L.metrics(preds, ys) if preds else None)


PREDICTION_MODEL = "elo K=30/provisional 15"
CHAMPION = f"champion ({PREDICTION_MODEL})"
RATING_MODEL = "openskill default (rating model)"
WALK_FORWARD_BURN_IN = 10
MIN_SIGMAS = 2.0


def _per_match_ll(preds, ys):
    """Log-loss per match, not averaged. Same eps as ladder.metrics."""
    eps = 1e-6
    return [-(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)))
            for p, y in zip(preds, ys)]


def challengers(matches, holdout_n, division_seed=None):
    """Champion vs challengers on matches no variant saw while fitting.

    holdout_n scores the last holdout_n matches. holdout_n = 0 walks forward
    instead: burn in on WALK_FORWARD_BURN_IN matches and score every match after,
    which is the season rather than its tail. The tail is what three digests in a
    row could not resolve -- at ten matches the standard error of the log-loss gap
    is wider than the gap.

    The champion is the Elo that makes the published predictions. The model
    behind the published ratings is an arm, so the digest keeps reporting the
    gap between the two.

    Variants vary `damping` as well as beta. Beta is the predicted spread; it moves
    log-loss by ~0.002 here, which is why every openskill arm used to land on top of
    the others. The damping constant is what actually binds; k=2 was tried as the
    champion and stays as an arm so the digest keeps reporting the gap to it.

    `division_seed` is applied to any variant that can take it, because production
    seeds by division -- an unseeded champion in this table is not the champion that
    runs. Elo has no seed_from_divisions, so elo arms stay unseeded; `seeded` on each
    row records which is which rather than leaving it to be assumed. Every arm takes
    the match's performance shares for the same reason: without them the champion
    row is the even-split ladder, which is not what runs when the flag is on.
    """
    if holdout_n:
        if len(matches) < holdout_n + 10:
            return []
        train_n = len(matches) - holdout_n
    else:
        if len(matches) < WALK_FORWARD_BURN_IN + 10:
            return []
        train_n = WALK_FORWARD_BURN_IN
    variants = {
        CHAMPION: L.prediction_model,
        RATING_MODEL: L.OpenSkill,
        "openskill damping k=2": lambda: L.OpenSkill(damping=2.0),
        "openskill damping k=12": lambda: L.OpenSkill(damping=12.0),
        "openskill beta x1.5": lambda: L.OpenSkill(beta=25 / 6 * 1.5),
        "openskill beta x2": lambda: L.OpenSkill(beta=25 / 6 * 2),
        "elo chess-anchored": L.Elo,
    }
    results = []
    for name, factory in variants.items():
        model = factory()
        seeded = bool(division_seed) and hasattr(model, "seed_from_divisions")
        if seeded:
            model.seed_from_divisions(*division_seed)
        for m in matches[:train_n]:
            model.update(m["t1"], m["t2"], m["y"], shares=m.get("shares"))
        preds, ys = [], []
        for m in matches[train_n:]:
            preds.append(model.predict(m["t1"], m["t2"]))
            ys.append(m["y"])
            model.update(m["t1"], m["t2"], m["y"], shares=m.get("shares"))
        # ladder.metrics already returns n.
        results.append(dict(name=name, seeded=seeded,
                            ll_series=_per_match_ll(preds, ys), **L.metrics(preds, ys)))
    return sorted(results, key=lambda r: r["log_loss"])


def beats_champion(results, min_sigmas=MIN_SIGMAS):
    """Challengers whose edge is bigger than the noise in the comparison.

    PAIRED, which is both correct and free: every variant scores the same matches in
    the same order, so the per-match difference has far less variance than either
    series. The old test was a flat 0.01 log-loss margin -- roughly a tenth of a
    standard error on a ten-match holdout, so it reported differences the sample could
    not resolve and did so three weeks running.
    """
    champ = next((r for r in results if r["name"] == CHAMPION), None)
    if champ is None:
        return []
    out = []
    for r in results:
        if r["name"] == CHAMPION:
            continue
        diffs = [c - x for c, x in zip(champ["ll_series"], r["ll_series"])]
        if len(diffs) < 2:
            continue
        gap = statistics.mean(diffs)
        se = statistics.stdev(diffs) / math.sqrt(len(diffs))
        if gap <= 0:
            continue
        # A gap with no spread at all is certain, not unmeasurable -- skipping it
        # here would suppress the one case that needs no judgement.
        if se > 0 and gap / se < min_sigmas:
            continue
        out.append({**r, "gap": gap, "gap_se": se,
                    "sigmas": gap / se if se > 0 else float("inf")})
    return sorted(out, key=lambda r: -r["sigmas"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default=os.environ.get("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"))
    ap.add_argument("--holdout", type=int, default=10, help="matches held out for champion/challenger")
    ap.add_argument("--use-performance", action="store_true",
                    help="split each result between team-mates by their KTPR v2 performance "
                         "in that match, instead of crediting everyone equally. OFF by default: "
                         "the plumbing is in place but the weighting is untuned, and tuning it "
                         "against a handful of matches would fit noise. Turn it on only once a "
                         "held-out comparison says it helps.")
    ap.add_argument("--performance-strength", type=float, default=PF.DEFAULT_STRENGTH,
                    help="how hard performance tilts the split (0 = even, today's behaviour)")
    ap.add_argument("--no-division-seed", action="store_true",
                    help="do NOT seed starting mu by division. Seeding is on by default "
                         "(drew's ruling 2026-09-30) because divisions never play each "
                         "other, so an unseeded ladder orders the pools only by chance. "
                         "The prior is weak and decays as results land. NOTE the consequence: "
                         "a seeded rating is partly an echo of the division it was seeded "
                         "from, so MMR can no longer independently validate promotion and "
                         "relegation -- use this flag for that comparison.")
    ap.add_argument("--season", type=int, default=None,
                    help="season number the methodology document's weeks count from. "
                         "Default: the season being played, or between seasons the newest "
                         "one that has started. The run fails rather than guess.")
    args = ap.parse_args()
    if not args.key:
        raise SystemExit("No key. Pass --key or set NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY.")

    matches, counts = build_league_matches(args.key)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    print(f"{len(matches)} completed league matches with rosters "
          f"({counts['pending']} scheduled/unplayed of {counts['total_scheduled']} total)")

    counts["performance_weighted"] = 0
    if args.use_performance:
        counts["performance_weighted"] = apply_performance(
            args.key, matches, counts.get("bindings") or {}, args.performance_strength)
        print(f"performance weighting ON (strength {args.performance_strength}): "
              f"{counts['performance_weighted']} of {len(matches)} matches split by KTPR; "
              f"the rest fall back to an even split")

    if not matches:
        digest = [f"# MMR weekly digest -- {now}\n",
                  "No completed league matches with reportable results yet.",
                  f"{counts['pending']} fixtures are scheduled and awaiting results.\n",
                  "The pipeline ran clean; there is simply nothing to rate yet. "
                  "This is the expected state before the season's first results are in."]
        for name in ("weekly_digest.md", "weekly_issue.md"):
            (HERE / name).write_text("\n".join(digest) + "\n", encoding="utf-8")
        (HERE / "weekly_summary.json").write_text(json.dumps(
            dict(generated_at=now, completed_matches=0, pending=counts["pending"],
                 has_findings=False, headline="No completed matches yet"), indent=1), encoding="utf-8")
        print("wrote weekly_digest.md (no matches yet)")
        return

    # Seeding is ON by default (drew's ruling 2026-09-30): divisions never play
    # each other, so without a prior the pools are only ordered by chance. It is
    # weak and decays -- see ladder.seed_from_divisions.
    seed = None
    if not args.no_division_seed:
        offsets = load_division_offsets()
        labels = counts.get("division_labels") or {}
        if offsets and labels:
            seed = (labels, offsets)
        else:
            print(f"division seeding SKIPPED: "
                  f"{len(offsets)} offsets, {len(labels)} labelled players")
    # Whether a run was seeded is a PUBLISHED fact, not a log line: a reader
    # comparing weeks has to be able to tell which ratings carried the prior.
    seed_state = dict(enabled=bool(seed),
                      offsets=(seed[1] if seed else {}),
                      labelled_players=len(seed[0]) if seed else 0)
    model, _, rating_metrics = run(matches, L.OpenSkill, division_seed=seed)
    # Predictions, their scores and the upsets come from the Elo; the ratings
    # written below come from OpenSkill. Two ladders over the same results.
    _, rows, metrics = run(matches, L.prediction_model)
    ratings = model.ratings()
    (HERE / "ratings_current.json").write_text(json.dumps(
        {str(p): r for p, r in sorted(ratings.items(), key=lambda kv: -kv[1]["ordinal"])}, indent=1), encoding="utf-8")

    # The website-ready payload, built every run so the operator step is a
    # single command over a file rather than a job that recomputes ratings on
    # a box with no business recomputing them. Nothing here publishes it --
    # see scripts/mmr_import_published.py.
    try:
        played = Counter(pid for m in matches for pid in m["t1"] + m["t2"])
        aliases = {row["id"]: row.get("alias") for row in fetch(args.key, "player", "id,alias", order="id")}
        payload = MMRP.build(ratings, played, aliases,
                             generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             source_report_count=counts.get("rated_on_actual_participants", 0))
        (HERE / "mmr_openskill_payload.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote mmr_openskill_payload.json ({len(payload['players'])} players "
              f"with an alias, min_matches={payload['min_matches']})")
    except RuntimeError as exc:      # publishing aid must never fail the run
        print(f"  mmr payload unavailable: {exc}")

    confident, upsets = confident_calls(rows)
    cand = challengers(matches, args.holdout, division_seed=seed)
    beat_champion = beats_champion(cand)

    digest = [f"# MMR weekly digest -- {now}\n",
              f"**{len(matches)} completed league matches** rated so far; "
              f"{counts['pending']} fixtures still scheduled.\n"]
    if counts.get("ringer_appearances"):
        digest.append(
            f"{counts['ringer_appearances']} ringer appearance(s) recorded this week -- a "
            "player who played for a team other than the one they're registered to. Recorded, "
            "but excluded from every rating those matches would otherwise have moved.\n")
    digest += ["## Prediction accuracy to date\n",
              f"| Metric | Value |", "|---|---|",
              f"| Matches predicted | {metrics['n']} |",
              f"| Calls made (an exact 50% is no call) | {metrics['calls']} |",
              f"| Accuracy of those calls | {L.format_accuracy(metrics['acc'])} |",
              f"| Log-loss | {metrics['log_loss']:.4f} |",
              f"| Brier | {metrics['brier']:.4f} |",
              f"| Calibration error (ECE) | {metrics['ece']:.4f} |",
              "",
              "Baseline for comparison: a coin flip scores 0.693 log-loss, 0.25 Brier, 50% accuracy.",
              "",
              "Predictions come from an Elo ladder over the same results; the ratings come from",
              f"OpenSkill, which scored {rating_metrics['log_loss']:.4f} log-loss and "
              f"{L.format_accuracy(rating_metrics['acc'])} accuracy on the {rating_metrics['calls']} "
              "of these matches it made a call on.",
              "",
              "**Lean** is the side the Elo favours. **Confidence** is its win probability for that",
              "side. Every player starts level and moves a bounded step per match, so early in a",
              "season most calls read near 50%.",
              "",
              "## Most recent results vs predictions\n",
              "| Match | Division | Lean | Confidence | Result | Side called |",
              "|---|---|---|---|---|---|"]
    for r in rows[-10:]:
        conf = max(r["p_home"], 1 - r["p_home"])
        ev = "" if r["evidence"] is None else f" · {r['evidence']:.0f} match{'' if r['evidence'] == 1 else 'es'} of evidence"
        winner = r["home"] if r["y"] == 1.0 else r["away"]
        called = {None: "no call", True: "yes", False: "NO"}[r["correct"]]
        digest.append(f"| {r['home']} vs {r['away']} | {r['division']} | {r['lean'] or 'even'} | {conf:.0%}{ev} | "
                      f"{winner} {r['home_score']}-{r['away_score']} | {called} |")
    dossier_span = (0, 0)
    if upsets:
        digest += ["", f"## Upsets worth a look ({len(upsets)} of {len(confident)} confident calls)\n",
                   f"Matches the model called at more than {CONFIDENT_MISS:.0%} and got wrong. Each is "
                   "either a real signal the rating is missing or a genuine surprise.\n",
                   "| Match | Lean | Confidence | Actually won | Margin |", "|---|---|---|---|---|"]
        for r in upsets[-8:]:
            winner = r["home"] if r["y"] == 1.0 else r["away"]
            digest.append(f"| {r['home']} vs {r['away']} | {r['lean']} | "
                          f"{max(r['p_home'], 1-r['p_home']):.0%} | {winner} | {r['margin']} |")
        start = len(digest)
        digest += upset_dossiers(args.key, upsets[-8:], counts.get("bindings") or {}, matches)
        dossier_span = (start, len(digest))
    elif not beat_champion:
        digest += ["", f"Nothing stood out: none of the {len(confident)} call(s) at more than "
                       f"{CONFIDENT_MISS:.0%} was wrong, and no challenger beat the champion."]
    if cand:
        scored = cand[0]["n"] if cand else 0
        how = (f"trained on the first {WALK_FORWARD_BURN_IN} matches, then scored on every one of "
               f"the {scored} after it (walk-forward)" if not args.holdout
               else f"trained on all but the last {args.holdout} matches, then scored on those "
                    f"{scored} held-out matches it never saw")
        digest += ["", "## Tuning check (champion vs challengers)\n",
                   f"Each variant {how}. Openskill arms carry production's division seeding; elo "
                   "cannot be seeded, so elo arms do not. Nothing is adopted automatically.\n",
                   "| Variant | Log-loss | Brier | Accuracy |", "|---|---|---|---|"]
        for c in cand:
            digest.append(f"| {c['name']} | {c['log_loss']:.4f} | {c['brier']:.4f} | {L.format_accuracy(c['acc'])} |")
        if beat_champion:
            b = beat_champion[0]
            digest += ["", f"**A challenger beat the champion**: {b['name']}, by "
                           f"{b['gap']:.4f} log-loss +/- {b['gap_se']:.4f} "
                           f"({b['sigmas']:.1f} SE, paired over {b['n']} matches). "
                           "Worth a human look before adopting.",
                       "", "Read the two metrics apart. Damping shrinks a prediction toward 50% "
                           "and cannot change which side is favoured, so a log-loss gap may be a "
                           "calibration-tuning gap -- compare the damping arms before concluding "
                           "anything about the rating system. An ACCURACY gap is an ordering "
                           "difference, and ordering is what seeding consumes."]
    (HERE / "weekly_digest.md").write_text("\n".join(digest) + "\n", encoding="utf-8")
    (HERE / "weekly_issue.md").write_text(
        "\n".join(public_body(digest, dossier_span)) + "\n", encoding="utf-8")
    summary = dict(
        generated_at=now, completed_matches=len(matches), pending=counts["pending"],
        ringer_appearances=counts.get("ringer_appearances", 0),
        prediction_model=PREDICTION_MODEL,
        accuracy=metrics["acc"], calls=metrics["calls"],
        log_loss=metrics["log_loss"], brier=metrics["brier"], ece=metrics["ece"],
        rating_model_accuracy=rating_metrics["acc"], rating_model_log_loss=rating_metrics["log_loss"],
        upsets=len(upsets), confident_calls=len(confident),
        challenger_beat_champion=bool(beat_champion),
        challenger_name=beat_champion[0]["name"] if beat_champion else None,
        has_findings=bool(upsets or beat_champion),
        division_seeded=seed_state["enabled"],
        division_offsets=seed_state["offsets"],
        headline=(f"{len(matches)} matches rated, {L.format_accuracy(metrics['acc'], '.0%')} accuracy"
                  + (f", {len(upsets)} upsets" if upsets else "")
                  + (", challenger beat champion" if beat_champion else "")),
    )
    (HERE / "weekly_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"accuracy={L.format_accuracy(metrics['acc'])} log_loss={metrics['log_loss']:.4f} upsets={len(upsets)}")
    print("wrote weekly_digest.md, weekly_summary.json, ratings_current.json")

    # The transparency document: equations, variables and current per-map
    # values, read from the code and from momentum_params.json (refit by
    # momentum_report.py). Same publish path as the ratings payload.
    #
    # Built here, after this run's summary exists, because the document carries
    # the week-by-week accuracy history and the prior weeks come from the
    # payload the last run published (restored from `mmr-ratings` by the
    # workflow). Read the prior BEFORE writing over it.
    import methodology as METH
    # Outside the try below: a season that cannot be named must fail the run,
    # not quietly skip the document.
    season = METH.resolve_season(
        fetch(args.key, "season", "id,number,state,starts_on", order="number,id"),
        datetime.now(timezone.utc).date(), args.season)
    print(f"methodology season: {season['number']} (starts {season['starts_on']})")
    try:
        prior_history, prior_season = METH.load_prior()
        doc = METH.build(METH.load_params(),
                         generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         season=season,
                         source_report_count=counts.get("rated_on_actual_participants", 0),
                         summary=summary, prior_history=prior_history,
                         prior_season=prior_season, division_seed=seed_state,
                         performance_enabled=counts["performance_weighted"] > 0)
        (HERE / "rating_methodology_payload.json").write_text(
            json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote rating_methodology_payload.json ({len(doc['momentum']['maps'])} maps, "
              f"{len(doc['version_history'])} week(s) of history)")
    except (RuntimeError, OSError, KeyError) as exc:
        print(f"  methodology payload unavailable: {exc}")

    # Optional like the two above: a failure here must not cost the ratings,
    # and one division document failing must not cost the other.
    try:
        reports, schema = division_reports(args.key, season)
    except RuntimeError as exc:
        reports = None
        print(f"  division documents unavailable: {exc}")
    for kind, module, count in ((SB.DIVISION_KIND, SB, "player_maps"),
                                (KB.AGGREGATE_KIND, KB, "placed_players")) if reports else ():
        try:
            document = module.build_by_division(reports, season_number=season["number"],
                                                report_schema_version=schema)
            problems = module.validate_for_import(document)
            if problems:
                raise RuntimeError("; ".join(problems))
            (HERE / f"{kind}_payload.json").write_text(
                json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"wrote {kind}_payload.json ({document[count]} {count} in "
                  f"{len(document['divisions'])} divisions, season {document['season_number']})")
        except (RuntimeError, OSError, KeyError) as exc:
            print(f"  {kind} unavailable: {exc}")


if __name__ == "__main__":
    main()
