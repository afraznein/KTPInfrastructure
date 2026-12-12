"""Map pick/ban veto for bracket matches — captain-driven, turn-gated.

The league's sequence (keep-the-prac `src/features/veto/sequence.ts`), for both
series lengths: bans = pool - series, picks = series - 1. With picks, two front
bans (TS then LS); with none, every ban is a front ban. Front bans and picks
alternate from TS, back bans alternate from LS, and the decider's side goes to
whoever banned last. The team that PICKS a map also picks its side.

On the 7-map pool this is the old fixed rule exactly (BO3 decider to TS, BO1 to
LS). Other pool sizes can hand the decider to the other seed.

State is the replayed action log in lan_veto; when complete the maps are written
to lan_bracket.map. Both are the running edition's: every edition reuses the
same bracket keys.
"""
from __future__ import annotations

from .config import edition

SIDES = ["Allies", "Axis"]
POOL_UNSET = "The map pool has not been announced yet, so the veto cannot start."


def pool_maps() -> list[str]:
    """The veto map pool — the configured LAN map list. The sequence adapts to
    however many maps it holds."""
    from . import schedule as sched
    return sched.map_pool()


def sequence(pool_size: int, best_of: int = 3) -> list[dict]:
    """Ordered veto steps for `pool_size` maps. Each step: {actor, action}.
    Mirrors the league's buildVetoSequence; change both together."""
    picks = best_of - 1
    bans = pool_size - best_of
    if pool_size < 2 or best_of < 1 or bans < 0:
        return []
    front = bans if picks == 0 else min(2, bans)
    steps: list[dict] = []
    last_ban = None
    for i in range(front):
        last_ban = "TS" if i % 2 == 0 else "LS"
        steps.append({"actor": last_ban, "action": "ban"})
    for i in range(picks):
        steps.append({"actor": "TS" if i % 2 == 0 else "LS", "action": "pick"})
    for i in range(bans - front):
        last_ban = "LS" if i % 2 == 0 else "TS"
        steps.append({"actor": last_ban, "action": "ban"})
    steps.append({"actor": last_ban or "TS", "action": "decider"})
    return steps


def _ts_ls(team_a: int, team_b: int) -> tuple[int, int]:
    """(TS team id, LS team id) by playoff seed — lower rank number is the top seed."""
    from . import bracket
    seed_of = {tid: rank for rank, tid in bracket._stored_rank_map().items()}
    ra, rb = seed_of.get(team_a, 999), seed_of.get(team_b, 999)
    return (team_a, team_b) if ra <= rb else (team_b, team_a)


def get_state(mkey: str):
    """Full veto state for a match, or None if the match key is unknown."""
    from . import bracket, db
    meta = bracket.active_by_key().get(mkey) or bracket.BY_KEY.get(mkey)
    if not meta:
        return None
    if meta["best_of"] not in (1, 3):
        return {"mkey": mkey, "label": meta["label"], "best_of": meta["best_of"],
                "supported": False, "ready": False}
    row = db.query_one(
        "SELECT b.team_a_id, b.team_b_id, ta.name AS a_name, tb.name AS b_name "
        "FROM lan_bracket b LEFT JOIN lan_teams ta ON ta.id=b.team_a_id "
        "LEFT JOIN lan_teams tb ON tb.id=b.team_b_id WHERE b.mkey=%s AND b.edition=%s",
        (mkey, edition())
    )
    base = {"mkey": mkey, "label": meta["label"], "best_of": meta["best_of"],
            "supported": True, "ready": False}
    if not row or not row["team_a_id"] or not row["team_b_id"]:
        return base
    ts_id, ls_id = _ts_ls(row["team_a_id"], row["team_b_id"])
    names = {row["team_a_id"]: row["a_name"], row["team_b_id"]: row["b_name"]}
    pool = pool_maps()
    seq = sequence(len(pool), meta["best_of"])
    actions = db.query_all("SELECT * FROM lan_veto WHERE mkey=%s AND edition=%s ORDER BY step_no",
                           (mkey, edition()))
    used = {a["map"] for a in actions if a["map"]}
    remaining = [m for m in pool if m not in used]
    step_no = len(actions)
    current = seq[step_no] if step_no < len(seq) else None
    complete = bool(seq) and step_no >= len(seq)
    result = [a["map"] for a in actions if a["action"] in ("pick", "decider")]
    # per-map display status for the board tiles
    map_status, order = {}, 0
    for a in actions:
        if not a["map"]:
            continue
        if a["action"] in ("pick", "decider"):
            order += 1
            map_status[a["map"]] = {"kind": "pick", "actor": a["actor"], "side": a["side"], "order": order}
        else:
            map_status[a["map"]] = {"kind": "ban", "actor": a["actor"]}
    current_team = None
    if current:
        current_team = ts_id if current["actor"] == "TS" else ls_id
    base.update(
        ready=True, ts_id=ts_id, ls_id=ls_id,
        ts_name=names.get(ts_id), ls_name=names.get(ls_id),
        pool=pool, remaining=remaining, used=used,
        seq=seq, actions=actions, step_no=step_no,
        current=current, current_team=current_team, map_status=map_status,
        complete=complete, result_maps=result, sides=SIDES,
    )
    return base


def act(mkey: str, by_discord, mapname, side):
    """Record the current step's action (validated against the live state).
    Finalises maps onto the bracket row when the sequence completes."""
    from . import db
    st = get_state(mkey)
    if not st or not st.get("ready"):
        raise ValueError("This veto isn't ready yet.")
    if st["complete"]:
        raise ValueError("This veto is already complete.")
    # Not complete and no step to take: the sequence is empty because the pool is.
    if not st.get("current"):
        raise ValueError(POOL_UNSET)
    cur = st["current"]
    action = cur["action"]
    if action == "decider":
        if len(st["remaining"]) != 1:
            raise ValueError("Decider isn't down to one map yet.")
        mapname, side = st["remaining"][0], (side or "").strip()
        if side not in SIDES:
            raise ValueError("Pick a side for the decider.")
    elif action == "ban":
        if mapname not in st["remaining"]:
            raise ValueError("That map isn't available to ban.")
        side = None
    elif action == "pick":
        if mapname not in st["remaining"]:
            raise ValueError("That map isn't available to pick.")
        side = (side or "").strip()
        if side not in SIDES:
            raise ValueError("Pick a side for your map.")
    try:
        db.execute(
            "INSERT INTO lan_veto (edition, mkey, step_no, actor, action, map, side, by_discord) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (edition(), mkey, st["step_no"], cur["actor"], action, mapname, side, by_discord),
        )
    except db.IntegrityError:
        # Another submit took this step first; the unique (edition, mkey, step) decides it.
        raise ValueError("That step was already recorded — reload to see the veto.")
    after = get_state(mkey)
    if after["complete"]:
        from . import bracket
        bracket.set_map(mkey, " / ".join(after["result_maps"])[:96] or None)


def undo_last(mkey: str, step_no: int, staff_request=None) -> dict:
    """Staff: take back the most recent step, which must be `step_no` (the one
    the confirm named). A finished veto's maps come off the bracket with it."""
    from . import admin_audit, db
    st = get_state(mkey)
    if not st or not st.get("ready") or not st["actions"]:
        raise ValueError("There is no veto step to undo.")
    last = st["actions"][-1]
    if last["step_no"] != step_no:
        raise ValueError("The veto moved on since you loaded the page; reload and check the log.")
    ed = edition()
    where = ("lan_veto", "mkey=%s AND edition=%s AND step_no=%s", (mkey, ed, step_no))
    what = " ".join(str(x) for x in (last["actor"], last["action"], last.get("map"), last.get("side")) if x)
    stmts = []
    if staff_request is not None:
        # Written only while the step is still there, so a double-submit logs once.
        stmts.append(admin_audit.guarded_stmt_request(
            staff_request, "veto_undo", f"bracket:{mkey}", what, None,
            table=where[0], where=where[1], where_params=where[2]))
    if st["complete"]:
        stmts.append(("UPDATE lan_bracket SET `map`=NULL WHERE mkey=%s AND edition=%s", (mkey, ed)))
    stmts.append((f"DELETE FROM {where[0]} WHERE {where[1]}", where[2]))
    db.execute_all(stmts)
    return last


def reset(mkey: str, staff_request=None):
    """Admin: wipe a veto so it can be re-run. The maps it chose go with it."""
    from . import admin_audit, db
    ed = edition()
    stmts = [("DELETE FROM lan_veto WHERE mkey=%s AND edition=%s", (mkey, ed)),
             ("UPDATE lan_bracket SET `map`=NULL WHERE mkey=%s AND edition=%s", (mkey, ed))]
    if staff_request is not None:
        stmts.append(admin_audit.stmt_request(staff_request, "veto_reset", f"bracket:{mkey}"))
    db.execute_all(stmts)
