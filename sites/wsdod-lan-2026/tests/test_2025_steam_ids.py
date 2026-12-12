"""The 2025 stats rows carry the roster's SteamIDs, and the page gets the links
without the ids.

Run: python -m pytest sites/wsdod-lan-2026/tests -q
"""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1]
STATS = SITE / "lan-stats"


def load(name):
    return json.loads((STATS / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def linker():
    spec = importlib.util.spec_from_file_location("link25", STATS / "link_2025_steam_ids.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def roster():
    return [(t["name"], p["name"], p.get("steam_id"))
            for t in load("philly-2025.json")["teams"] for p in t["players"]]


def rows():
    return [(b["key"], r) for b in load("lan-stats-2025.json")["boards"] for r in b["players"]]


def payload(html):
    return json.loads(re.search(r'<script id="lan-data-2025" type="application/json">(.*?)</script>',
                                html, re.S).group(1))


def test_every_row_resolves_to_exactly_one_roster_steam_id(linker, roster):
    no_id = set()
    for board, r in rows():
        want = linker.ALIASES.get(r["name"]) or linker.PUNCTUATION.get(r["name"]) or r["name"]
        hits = [x for x in roster if x[1] == want]
        assert len(hits) == 1, (board, r["name"], hits)
        assert r["steam_id"] == hits[0][2], (board, r["name"])
        if r["steam_id"] is None:
            no_id.add(r["name"])
    # The roster paste lost Miller's id; nothing else may be missing one.
    assert no_id == {"Miller"}
    ids = [r["steam_id"] for board, r in rows() if board == "group" and r["steam_id"]]
    assert len(ids) == len(set(ids))


def test_aliases_stay_on_their_team_and_claim_no_roster_player_twice(linker, roster):
    team_of = {name: team for team, name, _ in roster}
    claimed = {}
    for _, r in rows():
        want = linker.ALIASES.get(r["name"]) or linker.PUNCTUATION.get(r["name"]) or r["name"]
        assert claimed.setdefault(want, r["name"]) == r["name"]
        if r["name"] in linker.ALIASES:
            assert team_of[want] == linker.TEAMS[r["team"]], r["name"]
    assert set(linker.ALIASES) == {"chi", "paintball", "taylor", "ryanemo", "JaGGoN"}


def test_the_source_note_names_the_join_and_each_alias():
    note = " ".join(load("lan-stats-2025.json")["_source"])
    assert "joined by name from the operator-supplied roster" in note
    for pair in ("chi = ihc", "paintball = pb", "taylor = rolyat", "ryanemo = omenayr",
                 "JaGGoN = LaNGoN"):
        assert pair in note


def test_the_page_carries_the_links_and_no_steam_id(roster):
    html = (SITE / "design" / "prototype.html").read_text(encoding="utf-8")
    data = payload(html)
    raw = re.search(r'<script id="lan-data-2025" type="application/json">(.*?)</script>',
                    html, re.S).group(1)
    for _, _, sid in roster:
        if sid:
            assert sid not in raw
    assert "steam" not in raw.lower()
    people = data["people"]
    by_name = {}
    for day in data["days"]:
        for r in day["players"]:
            assert 0 <= r["p"] < len(people)
            assert by_name.setdefault(r["n"], r["p"]) == r["p"]
    assert len(set(by_name.values())) == len(people) == 72


def test_figures_on_the_page_are_the_workbook_figures(linker):
    data = payload((SITE / "design" / "prototype.html").read_text(encoding="utf-8"))
    boards = {b["key"]: {r["name"]: r for r in b["players"]}
              for b in load("lan-stats-2025.json")["boards"]}
    fields = {**linker.VERBATIM, **linker.EXTRA}
    for day in data["days"]:
        for r in day["players"]:
            src = boards[day["key"]][r["n"]]
            for short, full in fields.items():
                assert r[short] == src[full], (day["key"], r["n"], short)


def test_rerunning_the_linker_changes_nothing(tmp_path):
    root = tmp_path / "site"
    shutil.copytree(STATS, root / "lan-stats")
    shutil.copytree(SITE / "design", root / "design")
    out = subprocess.run([sys.executable, "-I", str(root / "lan-stats" / "link_2025_steam_ids.py")],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    for rel in ("lan-stats/lan-stats-2025.json", "design/prototype.html"):
        before = (SITE / rel).read_bytes().replace(b"\r\n", b"\n")
        after = (root / rel).read_bytes().replace(b"\r\n", b"\n")
        assert before == after, rel

