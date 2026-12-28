"""The weekly MMR run reports its own failure, and the report fetch is chunked.

The 2026-11-30 scheduled run died on PostgREST's statement timeout reading
`match_report` for every bound match in one request, and nothing said so: the
ratings branch just stopped moving.

`openskill` importorskips -- run_weekly imports ladder, which needs it.
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "mmr-weekly.yml"
sys.path.insert(0, str(ROOT / "scripts" / "mmr"))


def _steps():
    """The job's steps as dicts of their top-level keys plus the whole text as `run`.

    Read as text: the Tier 1 job has no YAML library.
    """
    body = WORKFLOW.read_text(encoding="utf-8").split("\n    steps:\n", 1)[1]
    steps = []
    for chunk in re.split(r"\n      - ", "\n" + body)[1:]:
        text = "        " + chunk
        step = {"run": text}
        for key in ("name", "id", "if", "uses"):
            m = re.search(r"^        %s: (.+)$" % key, text, re.M)
            if m:
                step[key] = m.group(1).strip()
        steps.append(step)
    return steps


def test_a_failed_run_reports_on_the_mmr_issue():
    steps = _steps()
    reporters = [s for s in steps if s.get("if") == "failure()"]
    assert len(reporters) == 1
    run = reporters[0]["run"]
    assert "--label mmr --state open" in run
    assert "gh issue comment" in run and "gh issue create" in run
    assert steps[-1] is reporters[0]


def test_the_failure_report_names_every_step_that_can_fail():
    steps = _steps()
    run = next(s for s in steps if s.get("if") == "failure()")["run"]
    ids = [s["id"] for s in steps if "id" in s]
    assert ids
    for step_id in ids:
        assert f"steps.{step_id}.outcome" in run
    named = [s for s in steps if s.get("if") != "failure()" and "uses" not in s]
    assert all("id" in s for s in named), [s["name"] for s in named if "id" not in s]


def test_match_reports_are_fetched_a_few_at_a_time(monkeypatch):
    pytest.importorskip("openskill")
    import run_weekly as RW

    calls = []

    def fake_fetch(key, table, select, extra="", **_):
        if table == "match_report":
            ids = extra.split("in.(", 1)[1].split(")", 1)[0].split(",")
            calls.append([i.strip('"') for i in ids])
            return [{"match_id": i.strip('"'), "revision": 1, "ratings": None} for i in ids]
        return []

    monkeypatch.setattr(RW, "fetch", fake_fetch)
    n = RW.REPORT_CHUNK * 3 + 1
    bindings = {f"fx{i}": {"game_match_id": f"gm{i:03d}"} for i in range(n)}
    RW.performance_scores("key", bindings)
    assert len(calls) == 4
    assert all(0 < len(c) <= RW.REPORT_CHUNK for c in calls)
    assert sorted(sum(calls, [])) == sorted(b["game_match_id"] for b in bindings.values())


def test_the_split_reads_only_the_components_the_rating_weights(monkeypatch):
    pytest.importorskip("openskill")
    import run_weekly as RW

    def player(name, kast_f, multikill):
        return {"name": name, "team": 1, "components":
                {"swing": 115.0, "output": 100.0, "kast_f": kast_f, "multikill": multikill}}

    ratings = {"ktpr_v2": {"status": "available",
                           "display_scale": {"components": {"center": 100, "per_z": 15}},
                           "players": [player("high", 130.0, 130.0), player("low", 70.0, 70.0)]}}

    def fake_fetch(key, table, select, extra="", **_):
        if table == "player":
            return [{"id": 1, "alias": "high"}, {"id": 2, "alias": "low"}]
        return [{"match_id": "gm1", "revision": 1, "ratings": ratings}]

    monkeypatch.setattr(RW, "fetch", fake_fetch)
    scores = RW.performance_scores("key", {7: {"game_match_id": "gm1"}})[7]
    assert scores[1] == scores[2] != 0


def test_report_chunks_are_sorted_and_cover_every_id():
    pytest.importorskip("openskill")
    import run_weekly as RW

    chunks = RW.report_id_chunks({"b", "a", "c"})
    assert chunks == [["a", "b", "c"]]
    assert RW.report_id_chunks(set()) == []
