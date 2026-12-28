"""The weekly issue posts every week, and an exact 50% forecast is no call.

`openskill` importorskips -- run_weekly imports ladder, which needs it.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "mmr-weekly.yml"
sys.path.insert(0, str(ROOT / "scripts" / "mmr"))


def _match(i, t1, t2, y):
    return dict(match_id=f"league-{i}", when=f"2026-10-{i + 1:02d}", home_team=f"home{i}",
                away_team=f"away{i}", division="Gold", t1=t1, t2=t2, y=y,
                home_score=int(y), away_score=int(1 - y), margin=1)


def _weekly(monkeypatch, tmp_path, matches):
    pytest.importorskip("openskill")
    import run_weekly as RW
    season = [dict(id=1, number=10, state="live", starts_on="2026-09-13")]
    monkeypatch.setattr(RW, "HERE", tmp_path)
    monkeypatch.setattr(RW, "build_league_matches", lambda key: (matches, dict(pending=2, total_scheduled=9)))
    monkeypatch.setattr(RW, "fetch", lambda key, table, *a, **k: season if table == "season" else [])
    monkeypatch.setattr(sys, "argv", ["run_weekly.py", "--key", "k"])
    RW.main()
    return ((tmp_path / "weekly_issue.md").read_text(encoding="utf-8"),
            json.loads((tmp_path / "weekly_summary.json").read_text(encoding="utf-8")))


def _issue_step():
    body = WORKFLOW.read_text(encoding="utf-8").split("- name: Open or update the findings issue\n", 1)[1]
    script = re.split(r"\n      (?:- |# )", body, maxsplit=1)[0].split("        run: |\n", 1)[1]
    return "\n".join(line[10:] for line in script.split("\n"))


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs a POSIX bash")
@pytest.mark.parametrize("open_issue", ["7", ""])
def test_a_week_with_no_findings_is_still_posted(tmp_path, open_issue):
    run_dir, bin_dir = tmp_path / "scripts" / "mmr", tmp_path / "bin"
    run_dir.mkdir(parents=True)
    bin_dir.mkdir()
    (run_dir / "weekly_summary.json").write_text(
        json.dumps(dict(has_findings=False, headline="106 matches rated, 66% accuracy")))
    (run_dir / "weekly_issue.md").write_text("# digest\n")
    log = tmp_path / "gh.log"
    gh = bin_dir / "gh"
    gh.write_text('#!/bin/bash\necho "$*" >> "$GH_LOG"\n[ "$2" = list ] && echo "$OPEN_ISSUE"\nexit 0\n')
    gh.chmod(0o755)
    (bin_dir / "python").symlink_to(sys.executable)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", REPO="o/r",
               GH_LOG=str(log), OPEN_ISSUE=open_issue)
    subprocess.run(["bash", "-c", _issue_step()], cwd=tmp_path, env=env, check=True)
    calls = log.read_text()
    assert ("issue comment 7" if open_issue else "issue create") in calls
    assert "MMR weekly: 106 matches rated, 66% accuracy" in calls


def test_the_issue_step_has_no_early_exit():
    step = _issue_step()
    assert "gh issue comment" in step and "gh issue create" in step
    assert "exit 0" not in step and "has_findings" not in step


def test_a_run_with_no_matches_still_writes_the_issue_body(monkeypatch, tmp_path):
    issue, summary = _weekly(monkeypatch, tmp_path, [])
    assert "No completed league matches" in issue
    assert summary["headline"]


def test_a_quiet_week_says_nothing_stood_out(monkeypatch, tmp_path):
    issue, summary = _weekly(monkeypatch, tmp_path, [_match(0, [1, 2], [3, 4], 1.0), _match(1, [1, 2], [3, 4], 1.0)])
    assert summary["has_findings"] is False
    assert "Nothing stood out" in issue


@pytest.mark.parametrize("y", [0.0, 1.0])
def test_an_exact_tie_is_neither_right_nor_wrong(y):
    pytest.importorskip("openskill")
    import ladder as L
    m = L.metrics([0.5, 0.8, 0.3], [y, 1.0, 1.0])
    assert (m["n"], m["calls"], m["acc"]) == (3, 2, 0.5)
    tie = L.metrics([0.5], [y])
    assert (tie["calls"], tie["acc"]) == (0, None)
    assert tie["log_loss"] == pytest.approx(0.6931)


@pytest.mark.parametrize("y", [0.0, 1.0])
def test_a_tied_match_is_shown_as_no_call(monkeypatch, tmp_path, y):
    # Two sides of new players: the Elo has nothing to separate them on.
    issue, summary = _weekly(monkeypatch, tmp_path, [_match(0, [1, 2], [3, 4], y)])
    assert (summary["accuracy"], summary["calls"]) == (None, 0)
    row = next(line for line in issue.split("\n") if line.startswith("| home0 vs away0"))
    assert "| even | 50% |" in row and row.endswith("| no call |")
    history = json.loads((tmp_path / "rating_methodology_payload.json").read_text(encoding="utf-8"))["version_history"]
    assert history[-1]["accuracy_pct"] is None


def test_a_lean_smaller_than_the_rounding_keeps_its_side():
    pytest.importorskip("openskill")
    from run_weekly import run

    class Barely:
        def predict(self, t1, t2): return 0.5004
        def update(self, *a, **k): pass

    _, rows, metrics = run([_match(0, [1], [2], 1.0)], Barely)
    assert rows[0]["p_home"] == 0.5
    assert (rows[0]["lean"], rows[0]["correct"], metrics["calls"]) == ("home0", True, 1)
