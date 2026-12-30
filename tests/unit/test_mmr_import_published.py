"""scripts/mmr_import_published.py: pull what CI published, hand it to import-mmr.

The importer and the HTTP opener are injected, so nothing here touches the
network or a database.
"""
from __future__ import annotations

import io
import json
import re
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts import mmr_import_published as M  # noqa: E402

RATINGS = {"kind": "mmr_openskill", "players": [], "generated_at": "2026-12-07T14:01:32+00:00"}
METHOD = {"kind": "rating_methodology"}


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(files: dict):
    """files: name -> bytes, or an exception to raise."""
    seen = []

    def opener(req, timeout=None):
        name = req.full_url.rsplit("/", 1)[-1]
        seen.append(req.full_url)
        val = files.get(name)
        if val is None:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        if isinstance(val, Exception):
            raise val
        return FakeResp(val)

    opener.seen = seen
    return opener


def recording_importer(rc=0):
    calls = []

    def importer(repo, path):
        calls.append((repo, path.name, json.loads(path.read_text(encoding="utf-8")),
                      path.resolve()))
        return rc

    importer.calls = calls
    return importer


def both():
    return {"mmr_openskill_payload.json": json.dumps(RATINGS).encode(),
            "rating_methodology_payload.json": json.dumps(METHOD).encode()}


def test_imports_both_published_payloads_in_order():
    imp = recording_importer()
    op = opener_for(both())
    assert M.run(ROOT, "https://example.test/base/", opener=op, importer=imp) == 0
    assert [c[1] for c in imp.calls] == ["mmr_openskill_payload.json",
                                        "rating_methodology_payload.json"]
    assert imp.calls[0][2] == RATINGS
    assert op.seen[0] == "https://example.test/base/mmr_openskill_payload.json"


def test_payload_is_staged_outside_the_checkout():
    imp = recording_importer()
    M.run(ROOT, "https://example.test", opener=opener_for(both()), importer=imp)
    for *_, path in imp.calls:
        assert ROOT.resolve() not in path.parents


def test_missing_ratings_payload_fails_without_importing():
    files = both()
    del files["mmr_openskill_payload.json"]
    imp = recording_importer()
    assert M.run(ROOT, "https://example.test", opener=opener_for(files), importer=imp) == 2
    assert imp.calls == []


def test_missing_methodology_is_skipped_not_failed():
    files = both()
    del files["rating_methodology_payload.json"]
    imp = recording_importer()
    assert M.run(ROOT, "https://example.test", opener=opener_for(files), importer=imp) == 0
    assert [c[1] for c in imp.calls] == ["mmr_openskill_payload.json"]


@pytest.mark.parametrize("bad", [
    urllib.error.URLError("dns"),
    TimeoutError("slow"),
])
def test_network_failure_exits_2(bad):
    files = both()
    files["mmr_openskill_payload.json"] = bad
    imp = recording_importer()
    assert M.run(ROOT, "https://example.test", opener=opener_for(files), importer=imp) == 2
    assert imp.calls == []


def test_server_error_is_a_fetch_failure_not_a_skip():
    files = both()
    files["rating_methodology_payload.json"] = urllib.error.HTTPError(
        "u", 503, "Unavailable", {}, None)
    imp = recording_importer()
    assert M.run(ROOT, "https://example.test", opener=opener_for(files), importer=imp) == 2


def test_non_json_body_is_refused_before_import():
    files = both()
    files["mmr_openskill_payload.json"] = b"<html>rate limited</html>"
    imp = recording_importer()
    assert M.run(ROOT, "https://example.test", opener=opener_for(files), importer=imp) == 2
    assert imp.calls == []


def test_oversized_body_is_refused(monkeypatch):
    monkeypatch.setattr(M, "MAX_BYTES", 10)
    imp = recording_importer()
    assert M.run(ROOT, "https://example.test", opener=opener_for(both()), importer=imp) == 2
    assert imp.calls == []


def test_import_refusal_propagates_and_later_payloads_still_run():
    imp = recording_importer(rc=1)
    assert M.run(ROOT, "https://example.test", opener=opener_for(both()), importer=imp) == 1
    assert len(imp.calls) == 2


def test_default_source_is_the_branch_the_workflow_publishes_to():
    wf = (ROOT / ".github/workflows/mmr-weekly.yml").read_text(encoding="utf-8")
    assert "git push --quiet origin mmr-ratings" in wf
    assert M.DEFAULT_BASE.endswith("/afraznein/KTPInfrastructure/mmr-ratings")
    for name, _ in M.PAYLOADS:
        assert f"git add {name}" in wf


def test_unit_runs_the_importer_as_the_reports_account():
    unit = (ROOT / "systemd/ktp-mmr-import.service").read_text(encoding="utf-8")
    reports = (ROOT / "systemd/ktp-reports.service").read_text(encoding="utf-8")
    for key in ("User", "Group", "WorkingDirectory"):
        want = re.search(rf"^{key}=(.*)$", reports, re.M).group(1)
        assert re.search(rf"^{key}=(.*)$", unit, re.M).group(1) == want
    exec_lines = re.findall(r"^ExecStart=(.*)$", unit, re.M)
    assert exec_lines == ["/bin/bash scripts/report_step.sh mmr-import "
                          "/usr/bin/python3 -m scripts.mmr_import_published --repo ."]
    assert re.search(r"^OnFailure=ktp-systemd-alert@%n\.service$", unit, re.M)
    # A shared log would freshen the report pipeline verifier's RAN check.
    assert "ktp-report-service.log" not in re.findall(r"^Standard\w+=(.*)$", unit, re.M)[0]


def test_timer_fires_after_the_weekly_ci_run():
    timer = (ROOT / "systemd/ktp-mmr-import.timer").read_text(encoding="utf-8")
    wf = (ROOT / ".github/workflows/mmr-weekly.yml").read_text(encoding="utf-8")
    ci_hour = int(re.search(r'cron: "0 (\d+) \* \* 1"', wf).group(1))
    m = re.search(r"^OnCalendar=\*-\*-\* (\d\d):(\d\d):00 UTC$", timer, re.M)
    assert m and int(m.group(1)) > ci_hour
    assert re.search(r"^Persistent=true$", timer, re.M)


def test_imported_kinds_are_ones_report_sync_publishes():
    src = (ROOT / "scripts/report_sync.py").read_text(encoding="utf-8")
    block = re.search(r"SYNCABLE_AGGREGATE_KINDS = \{(.*?)\}", src, re.S).group(1)
    for kind in ("mmr_openskill", "rating_methodology", "stat_baselines_division",
                 "ktpr_division_bands"):
        assert f'"{kind}"' in block
