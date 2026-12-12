"""Join the 2025 stats rows to the 2025 roster by name, and carry the join onto
the 2025 board.

Jane's workbook has no SteamIDs; the operator-supplied roster in philly-2025.json
does. This writes each row's roster SteamID into lan-stats-2025.json, then rebuilds
the #lan-data-2025 payload in design/prototype.html so the 2025 board gets the
same identity links the 2026 board has: one player across both stages, the
registered name and team, and the same player on the 2026 board.

No SteamID reaches the page. The payload carries an opaque index per player, the
same way the 2026 payload carries names and no ids. Figures are copied, never
recomputed: every figure already in the payload is checked against the JSON.

Re-runnable: a second run changes nothing.
"""
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
PROTOTYPE = os.path.join(BASE, "..", "design", "prototype.html")

# Jane's sheet name -> roster name, confirmed by the operator. Each pair is on
# the same team and leaves no roster player claimed twice (checked below).
ALIASES = {"chi": "ihc", "paintball": "pb", "taylor": "rolyat",
           "ryanemo": "omenayr", "JaGGoN": "LaNGoN"}
# The sheet dropped a trailing character the roster keeps.
PUNCTUATION = {"hildebrand": "hildebrand?", "ProstaR": "ProstaR!", "hypnotik": "hypnotik_"}

# The sheet's team labels against the roster's team names.
TEAMS = {"IcyHot": "icyHOT", "Thunder": "ONLAN THUNDER", "dicE": "dicE",
         "Gskill": "G.SKILL", "#under": "Under", "ukz": "ukz", "NoGo": "NoGo",
         "Clinic": "Clinic", "LATE": "LATELATELATE", "soul": "soul!",
         "BestBuds": "Best Buds", "Leftovers": "Leftovers"}
# Rostered on one team, played for another on the sheet.
TEAM_MOVES = {"Khoi": ("NoGo", "Leftovers")}

SOURCE_NOTE = [
    "steam_id on each row was joined by name from the operator-supplied roster in",
    "philly-2025.json (link_2025_steam_ids.py); no figure was changed. Five rows use a",
    "different name from the roster and were matched as aliases on the same team:",
    "chi = ihc and paintball = pb (Under), taylor = rolyat (G.SKILL), ryanemo = omenayr",
    "and JaGGoN = LaNGoN (Thunder). Three more differ only by a trailing character:",
    "hildebrand?, ProstaR!, hypnotik_. Khoi was entered on NoGo's roster but filled",
    "in for Leftovers after a last-minute withdrawal, so the sheet has him there.",
    "Miller's SteamID was cut off the roster paste, so his rows carry null.",
]


def load(name):
    with open(os.path.join(BASE, name), encoding="utf-8") as f:
        return json.load(f)


def roster_index(p25):
    """roster name -> (team, steam_id or None)."""
    out = {}
    for t in p25["teams"]:
        for p in t["players"]:
            if p["name"] in out:
                raise SystemExit("roster name twice: %s" % p["name"])
            out[p["name"]] = (t["name"], p.get("steam_id"))
    return out


def resolve(row, roster):
    """The roster name a stats row belongs to. Raises on anything unresolved."""
    name = row["name"]
    rname = ALIASES.get(name) or PUNCTUATION.get(name) or name
    if rname not in roster:
        raise SystemExit("no roster entry for stats row %r" % name)
    team, _ = roster[rname]
    expected = TEAMS[row["team"]]
    if team != expected and TEAM_MOVES.get(rname) != (team, row["team"]):
        raise SystemExit("%r: sheet team %s, roster team %s" % (name, row["team"], team))
    return rname


def link(s25, p25):
    """Every stats row's roster name; also checks no roster player is claimed by
    two different sheet names."""
    roster = roster_index(p25)
    claimed = {}
    names = {}
    for board in s25["boards"]:
        for row in board["players"]:
            rname = resolve(row, roster)
            if claimed.setdefault(rname, row["name"]) != row["name"]:
                raise SystemExit("roster %r claimed by %r and %r"
                                 % (rname, claimed[rname], row["name"]))
            names[row["name"]] = rname
    return names, roster


def with_steam_id(row, sid):
    out = {}
    for k, v in row.items():
        if k == "steam_id":
            continue
        out[k] = v
        if k == "name":
            out["steam_id"] = sid
    return out


def write_stats(s25, names, roster):
    for board in s25["boards"]:
        board["players"] = [with_steam_id(r, roster[names[r["name"]]][1])
                            for r in board["players"]]
    if SOURCE_NOTE[0] not in s25["_source"]:
        s25["_source"].extend(SOURCE_NOTE)
    with open(os.path.join(BASE, "lan-stats-2025.json"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write(json.dumps(s25, indent=1))


def players_2026(prototype):
    """SteamID -> (display name, team) for every player on the 2026 weekend board,
    named as that board names them."""
    stats = load("lan-stats.json")
    board = json.loads(re.search(r'<script id="lanboard-data" type="application/json">(.*?)</script>',
                                 prototype, re.S).group(1))
    by_day = {"08-01": {}, "08-02": {}}
    for w in board["views"]["weekend"]["players"]:
        for key, col in (("08-01", "d1"), ("08-02", "d2")):
            if w.get(col):
                by_day[key][w[col]] = (w["dn"], w["tm"])
    out = {}
    for key, rows in stats["days"].items():
        for p in rows["players"]:
            hit = by_day.get(key, {}).get(p["name"])
            if not hit:
                continue
            if out.setdefault(p["steam_id"], hit) != hit:
                raise SystemExit("2026 account %s maps to two board rows" % p["steam_id"])
    return out


VERBATIM = {"n": "name", "role": "role", "ktpr": "ktpr", "m": "matches", "k": "kills",
            "d": "deaths", "kd": "kd", "kph": "kills_per_half", "fph": "flags_per_half",
            "fl": "flags"}
EXTRA = {"att": "attendance", "kpm": "kills_per_match", "dph": "deaths_per_half",
         "fpm": "flags_per_match"}


def write_payload(s25, names, roster):
    with open(PROTOTYPE, encoding="utf-8", newline="") as f:
        html = f.read()
    pat = re.compile(r'(<script id="lan-data-2025" type="application/json">)(.*?)(</script>)', re.S)
    data = json.loads(pat.search(html).group(2))
    y26 = players_2026(html)

    order = []
    for board in s25["boards"]:
        for r in board["players"]:
            if names[r["name"]] not in order:
                order.append(names[r["name"]])
    people = []
    for rname in order:
        team, sid = roster[rname]
        entry = {"r": rname, "t": team}
        if sid and sid in y26:
            entry["y26"] = list(y26[sid])
        people.append(entry)
    index = {rname: i for i, rname in enumerate(order)}

    for day in data["days"]:
        board = next(b for b in s25["boards"] if b["key"] == day["key"])
        src = {r["name"]: r for r in board["players"]}
        if len(src) != len(day["players"]):
            raise SystemExit("%s: payload and JSON disagree on player count" % day["key"])
        for row in day["players"]:
            r = src[row["n"]]
            for short, full in VERBATIM.items():
                if row[short] != r[full]:
                    raise SystemExit("%s %s: payload %s=%r, JSON %r"
                                     % (day["key"], row["n"], short, row[short], r[full]))
            row["p"] = index[names[row["n"]]]
            for short, full in EXTRA.items():
                row[short] = r[full]
    data["people"] = people

    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    html = pat.sub(lambda m: m.group(1) + payload + m.group(3), html, count=1)
    with open(PROTOTYPE, "w", encoding="utf-8", newline="") as f:
        f.write(html)
    return people


def main():
    s25 = load("lan-stats-2025.json")
    p25 = load("philly-2025.json")
    names, roster = link(s25, p25)
    write_stats(s25, names, roster)
    people = write_payload(s25, names, roster)
    print("%d rows linked, %d players, %d also on the 2026 board"
          % (sum(len(b["players"]) for b in s25["boards"]), len(people),
             sum(1 for p in people if "y26" in p)))


if __name__ == "__main__":
    sys.exit(main())
