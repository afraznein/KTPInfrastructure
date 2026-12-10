"""Staff CSV exports of the weekend: group schedule and results, playoff series, standings."""
import csv
import io

from . import bracket, db, event_field, forfeits, standings
from . import schedule as sched
from .sheet import safe_cell

SCHEDULE_HEADER = ["round", "time", "match_id", "server", "map", "team_a", "tag_a", "team_b",
                   "tag_b", "score_a", "score_b", "status", "winner", "not_played"]
PLAYOFFS_HEADER = ["series", "label", "bracket", "stage", "best_of", "server", "maps", "team_a",
                   "tag_a", "team_b", "tag_b", "maps_won_a", "maps_won_b", "status", "winner",
                   "not_played"]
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
