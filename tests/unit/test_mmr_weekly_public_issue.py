"""The weekly MMR issue reuses one open issue and its public body has no per-player lines.

The workflow opened a new public issue every week from weekly_digest.md, which
carries per-player performance lines for each upset. Those now stay in the run
artifact; the issue gets weekly_issue.md, and one open issue is commented on.

`openskill` importorskips -- run_weekly imports ladder, which needs it.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "mmr-weekly.yml"
sys.path.insert(0, str(ROOT / "scripts" / "mmr"))


def test_public_body_drops_the_dossier_lines():
    pytest.importorskip("openskill")
    import dossier
    from run_weekly import DOSSIERS_ELSEWHERE, public_body

    head = ["# digest", "## Upsets worth a look (1)", "| A vs B | A | 80% | B | 3 |"]
    d = dossier.render([{"favoured": "A", "winner": "B",
                         "underperformed": [{"name": "player-one", "z": -1.5}],
                         "overperformed": [{"name": "player-two", "z": 1.2}]}])
    tail = ["", "## Tuning check (champion vs challengers)"]
    digest = head + d + tail
    body = public_body(digest, (len(head), len(head) + len(d)))
    text = "\n".join(body)
    assert "player-one" not in text and "player-two" not in text
    assert DOSSIERS_ELSEWHERE in body
    assert body[:len(head)] == head and body[-len(tail):] == tail
    assert "player-one" in "\n".join(digest)


def test_public_body_without_dossiers_is_the_digest():
    pytest.importorskip("openskill")
    from run_weekly import public_body

    digest = ["# digest", "nothing"]
    assert public_body(digest, (0, 0)) == digest


def test_workflow_posts_the_public_body_to_one_reused_issue():
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "--body-file weekly_digest.md" not in wf
    assert wf.count("--body-file weekly_issue.md") == 2
    assert "gh issue list" in wf and "--state open" in wf
    assert wf.index("gh issue list") < wf.index("gh issue create")
    assert "gh issue comment" in wf
