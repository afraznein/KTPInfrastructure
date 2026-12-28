"""Who has which server, and when: refuses a server two matches would share, and
gives a whole round its servers in one act.

A match holds its server for its allotted time until its result is in, so a
server is free again for the same slot once the match on it has been reported."""
from __future__ import annotations

import datetime as _dtm

from . import bracket as bkt
from . import db, ics, on_now, stations
from . import schedule as sched
from .config import edition

GROUP, PLAYOFF = on_now.GROUP, on_now.PLAYOFF
_TABLE = {GROUP: ("lan_schedule", "id"), PLAYOFF: ("lan_bracket", "mkey")}
# An edition with no dates still has a group day and a playoff day after it.
_NO_DATES = ics.Days("", "", "", _dtm.date(2000, 1, 1), _dtm.date(2000, 1, 2), ())


def _open_matches() -> list[dict]:
    """Every match and series with no result yet, with its allotted time."""
    days = on_now._safe(ics.days, None) or _NO_DATES
    utc = _dtm.timezone.utc
    found = on_now._group(days, utc) + on_now._playoffs(days, utc, undrawn=True)
    return [e for e in found if e["row"]["status"] != "final" and e["start"]]


def label(e: dict) -> str:
    """'Round 3' or 'Quarterfinal 1'."""
    if e["kind"] == GROUP:
        return f"Round {e['row']['round']}"
    return bkt.BY_KEY.get(e["ref"], {}).get("label", e["ref"])


def _named(e: dict) -> str:
    a, b = e["row"].get("a_name"), e["row"].get("b_name")
    return f"{label(e)}: {a} v {b}" if a and b else label(e)


def _overlap(a: dict, b: dict) -> bool:
    def end(e):
        return e["start"] + _dtm.timedelta(minutes=e["minutes"])
    return a["start"] < end(b) and b["start"] < end(a)


def _holder(entry: dict, server: int, entries: list[dict]) -> dict | None:
    return next((e for e in entries if e is not entry and e["row"]["station"] == server
                 and _overlap(entry, e)), None)


def refusal(kind: str, ref, server: int | None) -> str:
    """Why this match cannot have this server, or ''. No server is always allowed."""
    if server is None:
        return ""
    entries = _open_matches()
    entry = next((e for e in entries if (e["kind"], e["ref"]) == (kind, str(ref))), None)
    held = _holder(entry, server, entries) if entry else None
    if held is None:
        return ""
    return (f"Server {server} is taken at that time by {_named(held)}. Pick another server, "
            "or first report that match or take it off the server.")


def assign_round(kind: str, refs, request) -> tuple[list[dict], list[str]]:
    """Give each listed match that has no server the lowest one free at its time, in
    the order listed. Matches that have a server keep it, so pressing twice is safe.
    Returns (the matches given a server, the ones there was no free server for)."""
    from . import admin_audit
    entries, usable = _open_matches(), stations.Choices().usable
    by_ref = {e["ref"]: e for e in entries if e["kind"] == kind}
    given, left, stmts = [], [], []
    table, key = _TABLE[kind]
    for ref in map(str, refs):
        e = by_ref.get(ref)
        if e is None or e["row"]["station"] or not (e["row"]["team_a_id"] and e["row"]["team_b_id"]):
            continue
        n = next((n for n in usable if not _holder(e, n, entries)), None)
        if n is None:
            left.append(_named(e))
            continue
        e["row"]["station"] = n
        given.append(e)
        target = f"match:{ref}" if kind == GROUP else f"bracket:{ref}"
        action = "schedule_station" if kind == GROUP else "bracket_station"
        stmts += [(f"UPDATE {table} SET station=%s WHERE {key}=%s AND edition=%s", (n, ref, edition())),
                  admin_audit.stmt_request(request, action, target, None, n)]
    if stmts:
        db.execute_all(stmts)
    return given, left


def without_server(kind: str, rows) -> list[str]:
    """The refs in `rows` a round's button would act on: both teams known, no result, no server."""
    key = _TABLE[kind][1]
    return [str(r[key]) for r in rows if r["status"] != "final" and not r["station"]
            and r["team_a_id"] and r["team_b_id"]]


def unfinished_on(wanted) -> list[dict]:
    """Matches and series with no result whose server passes `wanted(number)`, as
    {server, what, page, anchor}. Series need both teams known."""
    out = []
    for m in sorted(sched.get_matches(), key=lambda m: (m["round"], m["id"])):
        if m["station"] and m["status"] != "final" and wanted(m["station"]):
            out.append({"server": m["station"], "page": "schedule", "anchor": f"match-{m['id']}",
                        "what": f"Round {m['round']}: {m['a_name']} v {m['b_name']}"})
    for s in bkt.get_bracket():
        if s["station"] and s["status"] != "final" and wanted(s["station"]):
            name = bkt.BY_KEY.get(s["mkey"], {}).get("label", s["mkey"])
            pair = f": {s['a_name']} v {s['b_name']}" if s["a_name"] and s["b_name"] else ""
            out.append({"server": s["station"], "page": "bracket", "anchor": f"bkt-{s['mkey']}",
                        "what": name + pair})
    return out


def stranded() -> list[dict]:
    """Unfinished matches on a server that is down or no longer on the Servers page."""
    try:
        known = stations.Choices()
        return [dict(x, why="is down" if x["server"] in known.down else "is not on the Servers page")
                for x in unfinished_on(lambda n: n not in known.usable)]
    except Exception:
        return []  # a warning is an extra; the page it sits on must still open


def call(what: str, row: dict, server: int) -> None:
    """Tell both captains they are up. Blocking: keep it off the event loop."""
    from . import notify
    notify.notify_captains(
        [row["team_a_id"], row["team_b_id"]],
        f"\U0001f3ae You're up — {what}: **{notify.md(row['a_name'])}** vs "
        f"**{notify.md(row['b_name'])}** on **Server {server}**. Report to your station.")


def call_all(given: list[dict]) -> None:
    for e in given:
        call(label(e), e["row"], e["row"]["station"])


def said(given: list[dict], left: list[str], where: str) -> tuple[str, bool]:
    """The result line for staff, and whether everything got a server."""
    if not given and not left:
        return f"Every match in {where} that can have a server already has one.", True
    text = (f"{where}: " + ", ".join(f"{e['row']['a_name']} v {e['row']['b_name']} on {e['row']['station']}"
                                     for e in given)) if given else f"{where}: no server given."
    if left:
        text = f"No free server at that time for {len(left)}: {'; '.join(left)}. {text}"
    return text, not left
