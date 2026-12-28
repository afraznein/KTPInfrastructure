"""Demo archive queries shared by the demos page and the JSON API."""
from __future__ import annotations

from . import bracket, db
from . import schedule as sched
from .config import edition


# Demos that belong to the weekend but not to a tournament match.
GENERIC = {"draft": "Draft night", "scrim": "Scrim", "12man": "12-man"}


def generic_options() -> list[dict]:
    """The non-match choices, in the same {value, label} shape as team_matches."""
    return [{"value": f"gen:{k}", "label": v} for k, v in GENERIC.items()]


def label_maps(ed: str | None = None) -> tuple[dict, dict]:
    """(schedule id -> label, bracket mkey -> label) for a demo's linked match,
    from the matches of the demo's own edition."""
    s_lbl = {m["id"]: f"Group R{m['round']}: {m['a_name']} v {m['b_name']}"
             for m in sched.get_matches(ed)}
    b_lbl = {b["mkey"]: bracket.BY_KEY.get(b["mkey"], {}).get("label", b["mkey"])
             for b in bracket.get_bracket(ed)}
    return s_lbl, b_lbl


def listing(team: int | None = None, ed: str | None = None) -> list[dict]:
    """One edition's uploaded demos (the running one unless named), newest
    first, each with its team name and match label."""
    ed = ed or edition()
    where, params = "WHERE d.edition=%s AND d.stored_name IS NOT NULL", [ed]
    if team:
        where, params = where + " AND d.team_id=%s", [ed, team]
    rows = db.query_all(
        "SELECT d.*, t.name AS team_name FROM lan_demos d "
        f"LEFT JOIN lan_teams t ON t.id = d.team_id {where} ORDER BY d.uploaded_at DESC",
        tuple(params),
    )
    s_lbl, b_lbl = label_maps(ed)
    for d in rows:
        d["match_label"] = (s_lbl.get(d["schedule_id"]) if d["schedule_id"]
                            else b_lbl.get(d["bracket_mkey"]) if d["bracket_mkey"]
                            else GENERIC.get(d.get("category")))
    return rows


def for_report(ed: str, schedule_id: int | None, bracket_id: int | None) -> list[dict]:
    """Uploaded demos attached to the game or series a report was linked to,
    oldest first. A bracket demo is attached to the series, so every map of it
    lists the same ones."""
    cols = ("SELECT d.id, d.alias, d.original_filename, d.size_bytes, t.name AS team_name "
            "FROM lan_demos d LEFT JOIN lan_teams t ON t.id = d.team_id ")
    if schedule_id:
        return db.query_all(
            cols + "WHERE d.edition=%s AND d.stored_name IS NOT NULL AND d.schedule_id=%s "
            "ORDER BY d.uploaded_at, d.id", (ed, schedule_id))
    if bracket_id:
        return db.query_all(
            cols + "JOIN lan_bracket b ON b.edition = d.edition AND b.mkey = d.bracket_mkey "
            "WHERE d.edition=%s AND d.stored_name IS NOT NULL AND b.id=%s "
            "ORDER BY d.uploaded_at, d.id", (ed, bracket_id))
    return []


def all_matches() -> list[dict]:
    """Every match and series with both teams known, for staff, who play for neither."""
    s_lbl, b_lbl = label_maps()
    names = {b["mkey"]: f"{b['a_name']} v {b['b_name']}" for b in bracket.get_bracket()
             if b["team_a_id"] and b["team_b_id"]}
    return ([{"value": f"sat:{i}", "label": lbl} for i, lbl in s_lbl.items()]
            + [{"value": f"bkt:{k}", "label": f"{b_lbl[k]}: {pair}"} for k, pair in names.items()])


def team_matches(team_id) -> list[dict]:
    """Matches this team played, as the {value, label} pairs the attach dropdown
    and /api/session both offer. 'sat:<id>' / 'bkt:<mkey>' round-trips to
    demo_routes._parse_match."""
    out = []
    for m in sched.get_matches():
        if team_id in (m["team_a_id"], m["team_b_id"]):
            opp = m["b_name"] if m["team_a_id"] == team_id else m["a_name"]
            out.append({"value": f"sat:{m['id']}", "label": f"Group R{m['round']} vs {opp}"})
    for b in bracket.get_bracket():
        if team_id in (b["team_a_id"], b["team_b_id"]):
            lbl = bracket.BY_KEY.get(b["mkey"], {}).get("label", b["mkey"])
            opp = b["b_name"] if b["team_a_id"] == team_id else b["a_name"]
            out.append({"value": f"bkt:{b['mkey']}", "label": f"{lbl} vs {opp or 'TBD'}"})
    return out
