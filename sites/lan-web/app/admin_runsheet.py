"""The weekend run sheet at the top of /admin: each phase, whether it is done,
the counts staff steer by, and a link to the page that moves it on."""
from __future__ import annotations


def _result(m: dict) -> bool:
    return (m.get("status") or "pending") != "pending" or m.get("winner_team_id") is not None


def group_progress(matches: list[dict]) -> dict:
    """Round N of M: N is the first round with a match still unreported."""
    matches = [m for m in matches if m.get("round") is not None]
    rounds = sorted({m["round"] for m in matches})
    if not rounds:
        return {"round": None, "of": 0, "open": 0, "no_server": 0, "done": False}
    current = next((r for r in rounds if any(not _result(m) for m in matches if m["round"] == r)), None)
    here = [m for m in matches if m["round"] == current] if current is not None else []
    return {"round": current, "of": len(rounds),
            "open": sum(1 for m in here if not _result(m)),
            "no_server": sum(1 for m in here if not _result(m) and m.get("station") in (None, "", 0)),
            "done": current is None}


def build(*, reg: dict, teams: int, pending: int, unpaid: int,
          checkin_open: bool, not_checked_in: int,
          skip_poll_open: bool, skip_map, seed_poll_open: bool, seeds_locked: bool,
          matches: list[dict], bracket_rows: list[dict], champion, placements_set: bool,
          stats_published: bool, awards_published: bool, every_map_played: bool = False) -> list[dict]:
    """Ordered steps: {key, title, state, counts, link, action, done}. The first
    step not done is the current one."""
    g = group_progress(matches)
    open_series = sum(1 for r in bracket_rows if r.get("team_a_id") and r.get("team_b_id") and not _result(r))
    steps = [
        {"key": "registration", "title": "Registration",
         "state": "open" if reg.get("open") else "closed",
         "counts": [(teams, "teams"), (pending, "awaiting approval"), (unpaid, "players unpaid")],
         "link": "admin_registration", "action": "Approve teams, mark fees",
         "done": not reg.get("open") and teams > 0 and pending == 0},
        {"key": "checkin", "title": "Check-in",
         "state": "open" if checkin_open else "closed",
         "counts": [(not_checked_in, "teams not checked in")],
         "link": "checkin", "action": "Open check-in, check teams in",
         "done": teams > 0 and not_checked_in == 0},
        {"key": "mapskip", "title": "Map-skip poll",
         "state": "open" if skip_poll_open else ("skip = " + skip_map if skip_map else "not run"),
         "counts": [], "link": "mapskip", "action": "Open, close and compute the poll",
         "done": bool(skip_map)},
        {"key": "seeds", "title": "Seeding poll and seeds",
         "state": "open" if seed_poll_open else ("locked" if seeds_locked else "not locked"),
         "counts": [], "link": "seeds", "action": "Close the poll and compute seeds",
         "done": seeds_locked},
        {"key": "group", "title": "Group stage",
         "state": ("not generated" if not g["of"] else
                   "all results in" if g["done"] else f"round {g['round']} of {g['of']}"),
         "counts": [(g["open"], "matches this round with no result"),
                    (g["no_server"], "of them with no server")] if g["of"] and not g["done"] else [],
         "link": "schedule", "action": "Generate matches, assign servers, enter results",
         "done": g["done"]},
        {"key": "bracket", "title": "Playoff bracket",
         "state": ("not generated" if not bracket_rows else
                   f"champion: {champion}" if champion else f"{open_series} series in play"),
         "counts": [], "link": "bracket", "action": "Generate the bracket, run vetoes, enter results",
         "done": bool(champion)},
        {"key": "placements", "title": "Final placements",
         "state": "published" if placements_set else "not published",
         "counts": [], "link": "placements", "action": "Publish the final standing",
         "done": placements_set},
        {"key": "release", "title": "Stats and awards release",
         "state": ", ".join(f"{n} {'public' if v else 'staff-only'}"
                            for n, v in (("stats", stats_published), ("awards", awards_published))),
         "counts": [], "link": None, "action": "Publish each with the button beside it",
         "done": stats_published and awards_published},
    ]
    if every_map_played and not (skip_poll_open or skip_map):
        steps = [s for s in steps if s["key"] != "mapskip"]  # nothing to vote on
    current = next((s for s in steps if not s["done"]), None)
    for s in steps:
        s["current"] = s is current
    return steps
