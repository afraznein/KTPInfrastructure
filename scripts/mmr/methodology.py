"""The `rating_methodology` season aggregate: how KTPR, MMR and momentum are
computed, with every variable and its current value, per map.

Published so the website can show it under Stats -- the equations, the
parameters, the sample each number was fitted on and how well it fit. The
numbers change as data lands (weekly refit), and this document changes with
them, so a reader always sees what the ratings on the site were actually
computed with.

It carries no player rows: nothing here is about anyone. Same publish path
as `mmr_openskill` (CI writes the file, ktp-mmr-import.timer imports it).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))          # scripts/: ktpr_v2, analytics_report_dto
sys.path.insert(0, str(HERE.parents[1]))      # repo root: analytics_report_dto imports scripts.*

import analytics_report_dto as DTO             # noqa: E402
import ladder                                  # noqa: E402
import mmr_payload as MMRP                     # noqa: E402
import performance as PF                       # noqa: E402
from ktpr_v2 import KtprV2Config               # noqa: E402
# Re-exported, never redefined. They live in a module of their own because the
# import command must reach them without importing this one, which drags the
# OpenSkill solver in through `ladder`.
from methodology_schema import (AGGREGATE_KIND, FORBIDDEN_KEYS,  # noqa: E402,F401
                                METHOD_VERSION, validate_for_import)

PARAMS = HERE / "momentum_params.json"

# Every number below is read from the code that uses it, never retyped, so
# this document cannot say one thing while the ratings do another.
_W = KtprV2Config()
_SCALE = {"center": int(DTO.KTPR_DISPLAY_CENTER), "scale": int(DTO.KTPR_DISPLAY_PER_Z), "floor": int(DTO.KTPR_DISPLAY_FLOOR)}
_INIT = ladder.OpenSkill().m.rating()
_ELO = ladder.prediction_model()

KTPR_V2 = {
    "name": "KTPR v2",
    "what": "Per-match performance rating. How well you played in this match, independent of who won.",
    "equation": "z = Σ w_c · z_c over the components available for the match; "
                "each z_c is the player's per-match z-score on that component "
                "(mean 0, spread 1 across the players in the match). "
                "A missing component's weight is redistributed over the rest. "
                "The weights are fitted to which team won the map; a component "
                "at weight 0 is shown but is not in the rating.",
    "components": [
        {"name": "swing", "weight": _W.swing_weight,
         "what": "attributed flag swing: the flag-control probability your kills and caps moved"},
        {"name": "kast_f", "weight": _W.kast_weight,
         "what": "KAST-F: share of your lives with a kill, assist, survival or trade in a flag fight"},
        {"name": "output", "weight": _W.output_weight, "what": "damage per life / 100 + kill/death ratio"},
        {"name": "multikill", "weight": _W.multikill_weight, "what": "fast 2k + 2·fast 3k + 4·fast 4k+"},
    ],
    "display": {"equation": f"max({_SCALE['floor']}, {_SCALE['center']} + {_SCALE['scale']}·z)",
                "center": _SCALE["center"], "scale": _SCALE["scale"], "floor": _SCALE["floor"],
                "what": f"{_SCALE['center']} is the match average; {_SCALE['center'] + _SCALE['scale']} is one spread above it"},
    "status": "provisional",
}

MMR = {
    "name": "MMR (OpenSkill)",
    "what": "Cross-match skill rating. How likely your side is to win, learned from results across the season. "
            "Carries an uncertainty that shrinks with matches played.",
    "model": "Plackett-Luce (openskill 6.2.0), two teams, each player's rating updated by the match result",
    "initial": {"mu": round(_INIT.mu, 3), "sigma": round(_INIT.sigma, 3),
                "what": "everyone starts here; sigma is the uncertainty"},
    "displayed": {"rating": "mu", "uncertainty": "sigma", "conservative": "mu − 3·sigma",
                  "what": "conservative is the value you are very likely at least as good as"},
    "min_matches": MMRP.MIN_MATCHES_FOR_DISPLAY,
    "prediction": {
        "model": "Elo over the same results: team strength is the mean of its players' ratings",
        "equation": "p = 1 / (1 + 10^(−d / 400)), d = home mean − away mean",
        "initial": _ELO.r.default_factory(),
        "k": {"established": _ELO.k, "provisional": _ELO.k_provisional,
              "provisional_matches": _ELO.provisional_games},
        "what": "match predictions come from a second ladder, not from the ratings shown. "
                "Over a season it called results better than the rating model did. "
                "It carries no uncertainty, which is why it is not the rating.",
        # The rating model's own prediction: still scored every week beside the Elo.
        "rating_model": {
            "equation": "p_damped = 0.5 + (p − 0.5) · n / (n + k)",
            "k": ladder.EVIDENCE_K,
            "n": "the thinner side's mean matches played",
            "what": "a prediction between two barely-rated sides is pulled toward a coin flip; "
                    "confidence is earned by evidence, not asserted by the model",
        },
    },
    "performance_weighting": {
        "enabled": False, "strength": PF.DEFAULT_STRENGTH,
        "what": "when on, a side's rating change is split by each player's KTPR contribution "
                "instead of evenly.",
    },
    "status": "provisional",
}

MOMENTUM = {
    "name": "Momentum credit",
    "what": "Objective value traced back to the plays that enabled it. A 4k that leads to a cap "
            "and then a capout is paid part of that objective value, decaying with the lag.",
    "mechanism": [
        "Every momentum event (multikill, cap, capout) is both a payout and a deposit for its team's ledger.",
        "Payout: the event's value is split between the actor(s) and the team's outstanding deposits; "
        "the deposits' share at lag d is 1 − 1/lift(d).",
        "Deposit: the event enters the ledger and forwards a fraction rho of anything it is later paid "
        "to the deposits that fed it — the secondary assist.",
        "An enemy cap clears the ledger.",
        "Kills earn nothing here; KTPR already counts them. This is objective lift only.",
    ],
    "status": "research — not yet a KTPR component",
}


# Run states a season is being played in; a season in setup or registration has no weeks yet.
PLAYING_STATES = ("live", "playoffs")


class SeasonUnresolved(RuntimeError):
    """No season can be named for this run; publishing under a guessed one is worse than not publishing."""


def resolve_season(seasons, run_date, number=None):
    """The season a run computes, as {"number", "starts_on"} (ISO date).

    `seasons` are ktp.season rows (number, state, starts_on). With `number`
    that season is used. Otherwise the season being played wins, and between
    seasons the newest season that has started: its results are the ones
    being rated. Every ambiguity raises rather than falling back.
    """
    rows = [s for s in (seasons or []) if isinstance(s, dict) and s.get("number") is not None]

    def start(row):
        d = as_date(row.get("starts_on"))
        if d is None:
            raise SeasonUnresolved(f"season {row['number']} has no starts_on; set it on the season row")
        return d

    if number is not None:
        match = [s for s in rows if int(s["number"]) == int(number)]
        if not match:
            raise SeasonUnresolved(f"season {number} is not in ktp.season")
        chosen = match[0]
    else:
        playing = [s for s in rows if s.get("state") in PLAYING_STATES]
        if len(playing) > 1:
            raise SeasonUnresolved(
                "more than one season is live or in playoffs: "
                + ", ".join(str(s["number"]) for s in playing) + "; pass --season")
        if playing:
            chosen = playing[0]
            if start(chosen) > run_date:
                raise SeasonUnresolved(
                    f"season {chosen['number']} is {chosen['state']} but starts_on "
                    f"{chosen['starts_on']} is after the run date {run_date}")
        else:
            started = [s for s in rows if as_date(s.get("starts_on")) is not None
                       and as_date(s.get("starts_on")) <= run_date]
            if not started:
                raise SeasonUnresolved(f"no season has started by {run_date}")
            chosen = max(started, key=lambda s: int(s["number"]))
    return {"number": int(chosen["number"]), "starts_on": start(chosen).isoformat()}


def as_date(value):
    """The date in a run's `generated_at`, or None if there isn't one.

    `weekly_summary.json` carries a DISPLAY timestamp, not ISO 8601 --
    run_weekly writes `strftime("%Y-%m-%d %H:%M UTC")`, e.g.
    "2026-09-21 18:57 UTC". Parsing only ISO here is what made the first cut of
    this feature emit an empty history against every real summary while the
    tests, which used invented ISO strings, passed. Both shapes are accepted,
    and `test_the_production_timestamp_format_parses` pins the real one.
    """
    s = str(value or "").strip()
    if not s:
        return None
    s = re.sub(r"\s+(UTC|GMT|Z)$", "", s)
    try:
        return datetime.fromisoformat(s).date()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def week_of(generated_at, season_start):
    """Season week number for a run's `generated_at`, or None if unreadable.

    Derived from the run's own timestamp, so a re-run of an old week lands on
    that week, not on today's.
    """
    d = as_date(generated_at)
    start = as_date(season_start)
    if d is None or start is None:
        return None
    days = (d - start).days
    return (days // 7) + 1 if days >= 0 else None


def week_entry(summary, season_start):
    """One `version_history` row from a `weekly_summary.json` dict.

    None when the summary carries no usable timestamp, or no rated matches --
    a week with nothing rated has no accuracy to report and must not land as
    a 0% row the reader would read as a regression.
    """
    if not isinstance(summary, dict):
        return None
    week = week_of(summary.get("generated_at"), season_start)
    matches = summary.get("completed_matches") or 0
    if week is None or not matches:
        return None
    upsets = summary.get("upsets") or 0
    accuracy = summary.get("accuracy")   # None when no forecast made a call
    return {
        "week": week,
        "date": as_date(summary["generated_at"]).isoformat(),
        "accuracy_pct": None if accuracy is None else round(accuracy * 100, 1),
        "log_loss": summary.get("log_loss"),
        # Absent on weeks published before the prediction model was named;
        # those weeks were scored by the rating model.
        **({"prediction_model": summary["prediction_model"]}
           if summary.get("prediction_model") else {}),
        "completed_matches": matches,
        # `upsets` are the confident calls that were wrong. Absent on weeks
        # published before the calls were counted: there a 0 may mean the
        # model never made a confident call, not that every one was right.
        **({"confident_calls": summary["confident_calls"]}
           if summary.get("confident_calls") is not None else {}),
        "upsets": upsets,
        "upsets_pct": round(upsets / matches * 100, 1),
        "headline": summary.get("headline", ""),
    }


def same_season_history(prior_history, prior_season, season):
    """The rows of a prior payload's history that belong to `season`.

    A payload from another season contributes nothing: week numbers restart,
    so its week 1 would overwrite this season's. A payload written before
    payloads named their season keeps only the rows dated on or after this
    season's start.
    """
    if not isinstance(prior_history, list):
        return []
    if isinstance(prior_season, dict) and prior_season.get("number") is not None:
        if int(prior_season["number"]) != int(season["number"]):
            return []
        return prior_history
    start = as_date(season["starts_on"])
    kept = []
    for row in prior_history:
        if not isinstance(row, dict):
            continue
        d = as_date(row.get("date"))
        if d is None or d >= start:
            kept.append(row)
    return kept


def merge_history(prior, entry):
    """`prior` history with `entry` folded in: one row per week, oldest first.

    A re-run of a week REPLACES that week's row rather than appending a second:
    every value is refit on the whole corpus each run, so the newer row is the
    truth about that week and two rows for one week would read as progression.
    """
    by_week = {}
    for row in prior or []:
        if isinstance(row, dict) and row.get("week") is not None:
            by_week[row["week"]] = row
    if entry:
        by_week[entry["week"]] = entry
    return [by_week[w] for w in sorted(by_week)]


def build(params, *, generated_at, season, source_report_count=0, report_schema_version=9,
          summary=None, prior_history=None, prior_season=None, division_seed=None,
          performance_enabled=False):
    """The payload. `params` is momentum_params.json as a dict.

    `season` is resolve_season()'s answer and is required: week numbers count
    from its start. `summary` is this run's `weekly_summary.json` as a dict,
    and `prior_history`/`prior_season` come from the previous published
    payload. All are passed in rather than read from disk: on a CI runner the
    checkout is fresh, so a file read here would find nothing and the history
    would silently stay empty.
    """
    if not isinstance(season, dict) or as_date(season.get("starts_on")) is None:
        raise SeasonUnresolved(f"build() needs a season with a starts_on, got {season!r}")
    season = {"number": int(season["number"]), "starts_on": as_date(season["starts_on"]).isoformat()}
    prior_history = same_season_history(prior_history, prior_season, season)
    maps = {}
    for mp, m in sorted(params.get("maps", {}).items()):
        maps[mp] = {
            "sample": {k: m[k] for k in ("halves", "official_halves", "multikills", "caps", "capouts")},
            "momentum_curves": m["curves"] if m.get("curves") else {"uses": "pooled"},
            "scoring": m["scoring"] if m.get("scoring") else {"uses": "fallback",
                                                                "fallback": params["definitions"]["fallback"]["scoring"]},
        }
        if not m.get("scoring") and m.get("scoring_rejected"):
            maps[mp]["scoring"]["rejected"] = m["scoring_rejected"]

    return {
        "kind": AGGREGATE_KIND,
        "method_version": METHOD_VERSION,
        "generated_at": generated_at,
        "provisional": True,
        "notice": "All values are refit as matches land and may change week to week. "
                  "Sample sizes and fit quality are shown so the reader can judge each number.",
        "ktpr_v2": KTPR_V2,
        "mmr": {**MMR, "division_seeding": _division_seeding(division_seed),
                "performance_weighting": {**MMR["performance_weighting"],
                                          "enabled": bool(performance_enabled)}},
        "momentum": {
            **MOMENTUM,
            "definitions": params.get("definitions", {}),
            "fitted_at": params.get("generated_at"),
            "corpus": params.get("corpus", {}),
            "rho": params.get("rho", {}),
            "pooled_curves": params.get("pooled", {}),
            "maps": maps,
        },
        "season": season,
        "version_history": merge_history(prior_history, week_entry(summary, season["starts_on"])),
        "source_report_count": int(source_report_count),
        "report_schema_version": int(report_schema_version),
    }


def _division_seeding(seed):
    """How the published ratings describe their own division prior.

    This has to be on the page, and it has to be honest, because seeding
    changes what the number MEANS: league divisions never play each other, so
    without a prior their rating pools are ordered only by chance -- and WITH
    one, a rating is partly an echo of the division it was seeded from. A
    reader comparing a bottom-gold player against a mid-silver player is
    entitled to know which of those two situations they are looking at.
    """
    seed = seed or {}
    enabled = bool(seed.get("enabled"))
    return {
        "enabled": enabled,
        "offsets_mu": seed.get("offsets") or {},
        "labelled_players": seed.get("labelled_players") or 0,
        "what": ("Starting rating is offset by the player's division, because divisions "
                 "do not play each other and so their rating pools cannot otherwise be "
                 "compared. The offset is measured on 12-mans, which do mix divisions."
                 if enabled else
                 "Starting rating is the same for every player regardless of division. "
                 "Divisions do not play each other, so ratings from different divisions "
                 "are NOT on a common scale and should not be compared directly."),
        "status": ("prior, not a measurement of this player -- it is an assumption about "
                   "their division that a handful of results will override"
                   if enabled else "no division prior applied"),
        "caveat": ("Because the prior comes from division, these ratings cannot be used as "
                   "independent evidence for promotion or relegation -- that would be "
                   "circular. Re-run with --no-division-seed for that comparison."
                   if enabled else None),
    }


def load_params(path=PARAMS):
    return json.loads(Path(path).read_text(encoding="utf-8"))


PAYLOAD = HERE / "rating_methodology_payload.json"


def weeks_lost(new_history, prior_history):
    """Weeks in `prior_history` that `new_history` has dropped.

    The history only ever grows: a week already published is a fact about the
    season, and the only reason to emit fewer is that something upstream lost
    them. The restore step cannot tell a transient clone failure from "the
    branch does not exist yet" -- both leave it with no prior payload -- so
    without this the publish would overwrite the season's earlier weeks in
    silence. Compared as SETS, not lengths: losing week 1 while gaining week 3
    keeps the count and is still a loss.
    """
    def ws(h):
        return {r["week"] for r in (h or [])
                if isinstance(r, dict) and r.get("week") is not None}
    return sorted(ws(prior_history) - ws(new_history))


def load_prior(path=PAYLOAD):
    """(version_history, season) of a previously published payload; ([], None) if there is none."""
    try:
        prior = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return [], None
    if not isinstance(prior, dict):
        return [], None
    history = prior.get("version_history")
    season = prior.get("season")
    return (history if isinstance(history, list) else [],
            season if isinstance(season, dict) else None)


def load_prior_history(path=PAYLOAD):
    """`version_history` from a previously published payload; [] if there is none.

    The previous payload is the only place a past week survives: every run
    starts from a fresh checkout, and the season's weeks live on the
    `mmr-ratings` branch, not in the repo. The weekly workflow restores that
    file into the workspace before the run so this finds it.
    """
    return load_prior(path)[0]


def publish_check(new_path, old_path):
    """(ok, message) for publishing `new_path` over `old_path` on the data branch.

    Only weeks of the season being published are protected: a new season's
    payload starts its own history and must not be refused for leaving the
    previous season's weeks behind (those stay in that season's published rows).
    """
    new_history, new_season = load_prior(new_path)
    old_history, old_season = load_prior(old_path)
    if isinstance(new_season, dict) and new_season.get("starts_on"):
        if (isinstance(old_season, dict) and old_season.get("number") is not None
                and int(old_season["number"]) != int(new_season.get("number", -1))):
            return True, (f"history check: season {new_season.get('number')} replaces season "
                          f"{old_season['number']}; publishing {len(new_history)} week(s)")
        old_history = same_season_history(old_history, old_season, new_season)
    lost = weeks_lost(new_history, old_history)
    if lost:
        return False, (f"::error::refusing to publish: the methodology history would lose "
                       f"week(s) {lost} (publishing {len(new_history)}, the branch has "
                       f"{len(old_history)}). The restore step most likely failed -- re-run "
                       f"the job rather than overwriting the season's history.")
    return True, f"history check: publishing {len(new_history)} week(s), none lost"


if __name__ == "__main__":
    # The weekly workflow's publish guard, run from the data branch's checkout:
    #   python methodology.py <payload about to publish> <payload already there>
    # Exits non-zero, with the annotation the job surfaces, if publishing would
    # drop a week of this season the branch already carries.
    _ok, _msg = publish_check(*sys.argv[1:3])
    if not _ok:
        raise SystemExit(_msg)
    print(_msg)
