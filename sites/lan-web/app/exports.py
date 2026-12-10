"""Staff CSV exports: group schedule and results, playoff series, standings, free agents,
the result log and the staff log."""
import csv
import io

from . import admin_audit, audit, bracket, db, event_field, forfeits, free_agents, standings
from . import schedule as sched
from .sheet import safe_cell

SCHEDULE_HEADER = ["round", "time", "match_id", "server", "map", "team_a", "tag_a", "team_b",
                   "tag_b", "score_a", "score_b", "status", "winner", "not_played"]
PLAYOFFS_HEADER = ["series", "label", "bracket", "stage", "best_of", "server", "maps", "team_a",
                   "tag_a", "team_b", "tag_b", "maps_won_a", "maps_won_b", "status", "winner",
                   "not_played"]
FREE_AGENTS_HEADER = ["listed_at", "alias", "role", "discord_name", "discord_id", "steam_id",
                      "steam_verified_at", "steam_shown_publicly", "experience", "availability",
                      "notes"]
RESULT_LOG_HEADER = ["id", "at", "scope", "ref", "match", "action", "by", "by_discord_id",
                     "was_a", "was_b", "was_winner", "was_status", "now_a", "now_b", "now_winner",
                     "now_status"]
STAFF_LOG_HEADER = ["id", "at", "by", "by_discord_id", "action", "action_label", "target",
                    "old_value", "new_value"]
STANDINGS_HEADER = ["rank", "team", "tag", "seed", "played", "wins", "losses", "draws",
                    "points_for", "points_against", "diff", "buchholz", "forfeit_wins"]


def _csv(header: list[str], rows) -> str:
    buf = io.StringIO()
    # Default CRLF terminator: CR stays a quoting trigger, so a name can't split a row.
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([safe_cell(v) for v in r])
    # BOM so Excel reads UTF-8 on a double-click; Sheets ignores it.
    return "\ufeff" + buf.getvalue()


def _winner(row: dict) -> str | None:
    if row.get("winner_team_id") is None:
        return None
    return row["a_name"] if row["winner_team_id"] == row["team_a_id"] else row["b_name"]


def schedule_csv() -> str:
    matches = sched.get_matches()
    known = forfeits.kinds("schedule") if any(forfeits.is_forfeit(m) for m in matches) else {}
    times = sched.round_times() if matches else {}
    return _csv(SCHEDULE_HEADER, (
        [m["round"], times.get(m["round"]), m["id"], m["station"], m["map"], m["a_name"],
         m["a_tag"], m["b_name"], m["b_tag"], m["score_a"], m["score_b"], m["status"],
         _winner(m), forfeits.label(m, m["id"], known)]
        for m in matches))


def playoffs_csv() -> str:
    rows = bracket.get_bracket()
    known = forfeits.kinds("bracket") if any(forfeits.is_forfeit(r) for r in rows) else {}
    meta = bracket.active_by_key()
    out = []
    for r in rows:
        m = meta.get(r["mkey"]) or bracket.BY_KEY.get(r["mkey"], {})
        out.append([r["mkey"], m.get("label"), r.get("bracket"), r.get("stage"), m.get("best_of"),
                    r.get("station"), r.get("map"), r.get("a_name"), r.get("a_tag"),
                    r.get("b_name"), r.get("b_tag"), r.get("score_a"), r.get("score_b"),
                    r.get("status"), _winner(r), forfeits.label(r, r["mkey"], known)])
    return _csv(PLAYOFFS_HEADER, out)


def standings_csv() -> str:
    matches = sched.get_matches()
    cond, params = event_field.where()
    teams = db.query_all(f"SELECT id, name, tag, seed FROM lan_teams WHERE {cond}",
                         params) if matches else []
    table = standings.compute_standings(teams, matches) if matches else []
    return _csv(STANDINGS_HEADER, (
        [s["rank"], s["team"]["name"], s["team"]["tag"], s["team"].get("seed"), s["played"],
         s["wins"], s["losses"], s["draws"], s["pf"], s["pa"], s["diff"], s["buchholz"],
         s["forfeit_wins"]]
        for s in table))


def free_agents_csv() -> str:
    """Everyone still listed: the staff view, so SteamIDs are included whatever the public sees."""
    return _csv(FREE_AGENTS_HEADER, (
        [f["created_at"], f["display_name"], f["role"], f["discord_name"], f["discord_id"],
         f["steam_id"], f.get("steam_verified_at"), "yes" if f.get("show_steam") else "no",
         f.get("experience"), f.get("availability"), f.get("notes")]
        for f in free_agents.admin_list()))


def label_result_rows(rows: list[dict]) -> list[dict]:
    """Adds the match label, who reported and both winners' names to result-log rows."""
    sched_lbl = {str(m["id"]): f"R{m['round']}: {m['a_name']} v {m['b_name']}"
                 for m in sched.get_matches()}
    brk_lbl = {}
    for r in bracket.get_bracket():
        lbl = bracket.BY_KEY.get(r["mkey"], {}).get("label", r["mkey"])
        brk_lbl[r["mkey"]] = f"{lbl}: {r.get('a_name') or '?'} v {r.get('b_name') or '?'}"
    team_names = {t["id"]: t["name"] for t in db.query_all("SELECT id, name FROM lan_teams")}
    ids = {int(r["actor"]) for r in rows if r["actor"]}
    actor_names = {}
    if ids:
        ph = ",".join(["%s"] * len(ids))
        for p in db.query_all(f"SELECT discord_id, display_name FROM lan_players "
                              f"WHERE discord_id IN ({ph})", tuple(ids)):
            actor_names[int(p["discord_id"])] = p["display_name"]
    for r in rows:
        r["label"] = sched_lbl.get(r["ref"]) if r["scope"] == "schedule" else brk_lbl.get(r["ref"], r["ref"])
        r["actor_name"] = actor_names.get(int(r["actor"])) if r["actor"] else None
        r["prev_winner_name"] = team_names.get(r["prev_winner"])
        r["new_winner_name"] = team_names.get(r["new_winner"])
    return rows


def result_log_csv() -> str:
    """The running edition's whole result log, oldest first: the page shows only the newest."""
    rows = label_result_rows(audit.all_rows())
    return _csv(RESULT_LOG_HEADER, (
        [r["id"], r["created_at"], r["scope"], r["ref"], r["label"], r["action"], r["actor_name"],
         r["actor"], r["prev_a"], r["prev_b"], r["prev_winner_name"], r["prev_status"],
         r["new_a"], r["new_b"], r["new_winner_name"], r["new_status"]]
        for r in rows))


def staff_log_csv(action: str = "", target: str = "") -> str:
    """The staff log under the same filter as its page, oldest first. It spans every edition."""
    return _csv(STAFF_LOG_HEADER, (
        [r["id"], r["at"], r["actor_name"], r["actor"], r["action"], admin_audit.label(r["action"]),
         r["target"], r["old_value"], r["new_value"]]
        for r in admin_audit.all_rows(action, target)))
