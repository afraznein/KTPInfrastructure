"""Weighted peer-ranking seed computation + ballot storage.

Each captain ranks the OTHER teams (1 = strongest). Ballots are weighted by
the submitting team's own consensus standing, iterated to a fixed point so
the strong teams' opinions count more without being arbitrary. Lower score =
stronger = better seed."""
from __future__ import annotations

from . import event_field
from .config import edition

# db is imported lazily inside the persistence helpers so the pure algorithm
# below is importable (and unit-testable) without a MySQL driver present.


# ── pure algorithm (no DB; unit-tested) ──────────────────────────────────
def compute_seeds(ballots: dict[int, dict[int, int]], team_ids: list[int],
                  max_iter: int = 25):
    """Returns (standing, score, weight).

    ballots: {voting_team_id: {ranked_team_id: rank}}  (rank 1 = strongest)
    standing: team ids strongest→weakest.  Deterministic fixed point."""
    teams = list(team_ids)
    voters = [v for v in teams if ballots.get(v)]
    weight = {t: 1.0 for t in teams}
    worst = float(len(teams))  # score for a team nobody ranked
    standing = sorted(teams)

    for _ in range(max_iter):
        score = {}
        for j in teams:
            num = den = 0.0
            for v in voters:
                if v == j:
                    continue
                r = ballots[v].get(j)
                if r is None:
                    continue
                num += weight[v] * r
                den += weight[v]
            score[j] = num / den if den else worst
        new_standing = sorted(teams, key=lambda t: (score[t], t))
        pos = {t: i + 1 for i, t in enumerate(new_standing)}
        weight = {t: float(len(teams) + 1 - pos[t]) for t in teams}  # 1st ballot heaviest
        if new_standing == standing:
            return new_standing, score, weight
        standing = new_standing
    return standing, score, weight


# ── persistence ──────────────────────────────────────────────────────────
def save_ballot(voting_team_id: int, ranks: dict[int, int], submitted_by: int | None = None):
    """ranks: {ranked_team_id: rank}. Replaces any prior ballot for this team."""
    from . import db
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM lan_seed_ballots WHERE voting_team_id=%s", (voting_team_id,))
        for ranked_id, rank in ranks.items():
            cur.execute(
                "INSERT INTO lan_seed_ballots (voting_team_id, ranked_team_id, rank_pos, submitted_by) "
                "VALUES (%s, %s, %s, %s)",
                (voting_team_id, ranked_id, rank, submitted_by),
            )


def get_all_ballots() -> dict[int, dict[int, int]]:
    from . import db
    # Ballots carry their edition through the voting team; past editions' stay in the table.
    rows = db.query_all(
        "SELECT b.voting_team_id, b.ranked_team_id, b.rank_pos FROM lan_seed_ballots b "
        "JOIN lan_teams t ON t.id = b.voting_team_id WHERE t.edition=%s", (edition(),))
    out: dict[int, dict[int, int]] = {}
    for r in rows:
        out.setdefault(r["voting_team_id"], {})[r["ranked_team_id"]] = r["rank_pos"]
    return out


def get_team_ballot(voting_team_id: int) -> dict[int, int]:
    from . import db
    rows = db.query_all(
        "SELECT ranked_team_id, rank_pos FROM lan_seed_ballots WHERE voting_team_id=%s ORDER BY rank_pos",
        (voting_team_id,),
    )
    return {r["ranked_team_id"]: r["rank_pos"] for r in rows}


def source_key() -> str:
    """Whether this edition's locked seeds came from the vote or from staff."""
    return f"seeds_from:{edition()}"


def compute_and_store(staff_request=None):
    """Compute seeds from current ballots and write them onto lan_teams.seed.
    Only public teams are seeded; any other team in this edition loses a stale seed."""
    from . import admin_audit, db
    cond, params = event_field.seedable()
    ids = [t["id"] for t in db.query_all(f"SELECT id FROM lan_teams WHERE {cond}", params)]
    ballots = get_all_ballots()
    standing, score, weight = compute_seeds(ballots, ids)
    stmts = [("UPDATE lan_teams SET seed=NULL WHERE edition=%s", (edition(),))]
    stmts += [("UPDATE lan_teams SET seed=%s WHERE id=%s", (seed, tid))
              for seed, tid in enumerate(standing, 1)]
    stmts.append(set_setting_stmt(source_key(), "vote"))
    if staff_request is not None:
        stmts.append(admin_audit.stmt_request(staff_request, "seeds_compute", "seeds", None,
                                              ",".join(str(t) for t in standing)))
    db.execute_all(stmts)
    return standing, score, weight


def set_by_hand(order: list[int], staff_request):
    """Write a staff-chosen seed order (strongest first) onto lan_teams.seed, the
    same columns compute_and_store writes, so the draw cannot tell them apart."""
    from . import admin_audit, db
    cond, params = event_field.seedable()
    before = db.query_all(f"SELECT id, seed FROM lan_teams WHERE {cond} ORDER BY seed, id", params)
    old = ",".join(str(r["id"]) for r in before if r["seed"] is not None) or None
    stmts = [("UPDATE lan_teams SET seed=NULL WHERE edition=%s", (edition(),))]
    stmts += [("UPDATE lan_teams SET seed=%s WHERE id=%s", (n, tid)) for n, tid in enumerate(order, 1)]
    stmts.append(set_setting_stmt(source_key(), "staff"))
    stmts.append(admin_audit.stmt_request(staff_request, "seeds_set", "seeds", old,
                                          ",".join(str(t) for t in order)))
    db.execute_all(stmts)


def locked_table(seeds: dict[int, dict], ballots: dict[int, dict[int, int]]) -> dict:
    """The locked seeds as a table: {rows, by_staff, from_count}. A row carries its
    vote score only while the stored order is the one these ballots give, so a
    score never sits beside a seed it did not produce."""
    order = [seeds[n]["id"] for n in sorted(seeds)]
    standing, score, _ = compute_seeds(ballots, order) if ballots else ([], {}, {})
    from_count = bool(ballots) and standing == order
    source = get_setting(source_key())
    return {
        "rows": [{"seed": n, "team": seeds[n],
                  "score": score[seeds[n]["id"]] if from_count else None} for n in sorted(seeds)],
        "from_count": from_count,
        # Seeds locked before the source was recorded are judged by the order alone.
        "by_staff": source == "staff" if source else not from_count,
    }


# ── poll state (lan_settings) ─────────────────────────────────────────────
# Event state that belongs to one edition. Each is stored as '<name>:<edition>',
# so opening the next event starts with every poll closed, nothing drawn and
# nothing published, and the last event's values stay with it.
EDITION_SETTINGS = frozenset({
    "poll_open", "map_skip_poll_open", "skip_map", "active_draw",
    "playoff_seeds", "playoff_team_count", "final_placements",
})


def setting_key(key: str, ed: str | None = None) -> str:
    """The lan_settings row a setting lives in: the edition's own for event
    state, the bare name for site-wide settings. Publish flags go through
    flag_key, which every reader of one already calls."""
    if key in EDITION_SETTINGS or key.startswith("active_draw_"):
        return f"{key}:{ed or edition()}"
    return key


def get_setting(key: str, default=None, ed: str | None = None):
    from . import db
    row = db.query_one("SELECT v FROM lan_settings WHERE k=%s", (setting_key(key, ed),))
    return row["v"] if row else default


def set_setting_stmt(key: str, value, ed: str | None = None):
    """Unexecuted, for callers pairing this with an audit row in one transaction."""
    return ("INSERT INTO lan_settings (k, v) VALUES (%s, %s) ON DUPLICATE KEY UPDATE v=VALUES(v)",
            (setting_key(key, ed), str(value)))


def set_setting(key: str, value):
    from . import db
    db.execute(*set_setting_stmt(key, value))


def poll_is_open() -> bool:
    return get_setting("poll_open", "0") == "1"


# ── publish gates (staff review before public reveal) ─────────────────────
# Results/schedules are computed the moment a poll closes or a schedule is
# generated, but stay staff-only until an admin explicitly publishes them —
# so staff can eyeball everything before it goes public. Admins always see the
# unpublished view; publishing is a reversible toggle. Same shape as the
# final-placements gate (published-or-nothing for the public).
PUBLISH_FLAGS = frozenset({
    "seeding_results_published",
    "map_skip_results_published",
    "schedule_sat_published",
    "schedule_sun_published",
    # Post-event, and independent of each other: the numbers can go public
    # while staff are still deciding which awards to tick.
    "stats_published",
    "awards_published",
})



def flag_key(flag: str, ed: str | None = None) -> str:
    """The lan_settings key a publish flag lives under: the edition's own row,
    so opening a new event never inherits the last one's reveal."""
    return f"{flag}:{ed or edition()}"


def is_published(flag: str, ed: str | None = None) -> bool:
    return get_setting(flag_key(flag, ed), "0") == "1"


def stats_public(ed: str | None) -> bool:
    """A past edition's stats are its published record; only the running
    edition waits for its flag. No edition reads as the running one."""
    current = edition()
    if (ed or current) != current:
        return True
    return is_published("stats_published", current)


def reveal_poll_results(is_admin: bool, poll_open: bool, published: bool,
                        viewer_on_team: bool = False) -> bool:
    """Who may see a poll's tally/ballots.

    While voting is OPEN the poll is blind: anyone on a competing team is hidden
    from the results — including staff who are also captains/players — so no one
    peeks before their team votes. Only neutral (teamless) staff may watch it
    fill in. Once voting CLOSES, staff see everything; the public sees it only
    after an admin publishes the result."""
    if poll_open:
        return is_admin and not viewer_on_team
    return is_admin or published


def reveal_schedule(is_admin: bool, published: bool) -> bool:
    """A generated schedule/bracket shows to the public only once staff publish
    it. Staff always see it for review."""
    return is_admin or published
