#!/usr/bin/env python3
"""Fail a Tier 2 run on any skipped test the checked-in baseline does not name.

A skipped integration test reads exactly like a passing one in the job result,
the last-run marker and the heartbeat. So every skip has to be a decision
someone checked in (tests/integration/skip_baseline.json, node id plus reason),
and a skip that nobody decided fails the run.

The other direction never fails: a baselined test that now passes, or that did
not skip for some other reason, is printed so the baseline can be shrunk.

Input is the session report tests/integration/conftest.py writes when
KTP_TIER2_REPORT_PATH is set. With --annotate-report the verdict is written back
into that report, so the Discord embed built from it cannot read green while
the job is red.

Exit codes: 0 every skip is baselined; 1 at least one skip is not;
2 the report or the baseline could not be read (never a pass).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

EXIT_OK = 0
EXIT_UNBASELINED = 1
EXIT_UNREADABLE = 2


class InputError(Exception):
    pass


@dataclass
class Verdict:
    unbaselined: list[str] = field(default_factory=list)
    now_passing: list[str] = field(default_factory=list)
    not_skipped: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.unbaselined


def load_baseline(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as ex:
        raise InputError(f"cannot read skip baseline {path}: {ex}") from ex
    entries = data.get("skips") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise InputError(f"{path}: expected an object with a 'skips' list")
    baseline: dict[str, str] = {}
    for entry in entries:
        nodeid = entry.get("nodeid") if isinstance(entry, dict) else None
        reason = entry.get("reason") if isinstance(entry, dict) else None
        if not isinstance(nodeid, str) or not nodeid.strip():
            raise InputError(f"{path}: entry without a nodeid: {entry!r}")
        if not isinstance(reason, str) or not reason.strip():
            raise InputError(f"{path}: {nodeid} has no reason; say why it may skip")
        if nodeid in baseline:
            raise InputError(f"{path}: {nodeid} is listed twice")
        baseline[nodeid] = reason
    return baseline


def load_report(path: Path) -> tuple[dict[str, str], set[str]]:
    """Return ({skipped nodeid: reason}, {passed nodeids}) from a session report."""
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as ex:
        raise InputError(f"cannot read Tier 2 report {path}: {ex}") from ex
    if not isinstance(report, dict):
        raise InputError(f"{path}: not a JSON object")
    # A report from a conftest that predates the lists would otherwise read as
    # "nothing skipped" and pass.
    skipped_list = report.get("skipped_tests")
    passed_list = report.get("passed_tests")
    if not isinstance(skipped_list, list) or not isinstance(passed_list, list):
        raise InputError(f"{path}: no skipped_tests/passed_tests lists; the conftest did not record them")
    if len(skipped_list) != int(report.get("skipped", -1)):
        raise InputError(
            f"{path}: skipped_tests holds {len(skipped_list)} entries but the session "
            f"counted {report.get('skipped')} skips; refusing to judge a partial list")
    skipped: dict[str, str] = {}
    for entry in skipped_list:
        if not isinstance(entry, dict) or not isinstance(entry.get("nodeid"), str):
            raise InputError(f"{path}: malformed skipped_tests entry {entry!r}")
        skipped.setdefault(entry["nodeid"], str(entry.get("reason") or ""))
    return skipped, {str(n) for n in passed_list}


def compare(baseline: dict[str, str], skipped: dict[str, str], passed: set[str]) -> Verdict:
    gone = set(baseline) - set(skipped)
    return Verdict(
        unbaselined=sorted(set(skipped) - set(baseline)),
        now_passing=sorted(gone & passed),
        not_skipped=sorted(gone - passed),
    )


def render(verdict: Verdict, baseline: dict[str, str], skipped: dict[str, str]) -> list[str]:
    lines = [f"Tier 2 skip baseline: {len(skipped)} skipped, {len(baseline)} baselined."]
    for nodeid in verdict.unbaselined:
        lines.append(f"::error::Skipped but not in the skip baseline: {nodeid}")
        lines.append(f"    reason given: {skipped[nodeid] or '<none>'}")
    for nodeid in verdict.now_passing:
        lines.append(f"::notice::Baselined skip now PASSES; remove it from the baseline: {nodeid}")
    for nodeid in verdict.not_skipped:
        lines.append(f"::notice::Baselined skip did not skip and did not pass "
                     f"(failed, xfailed, deselected or removed): {nodeid}")
    if verdict.unbaselined:
        lines.append("A new skip must be added to tests/integration/skip_baseline.json, with "
                     "its reason, in the same PR that introduces it (tests/integration/README.md).")
    else:
        lines.append("Every skip is baselined.")
    return lines


def annotate(report_path: Path, verdict: Verdict) -> None:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["unbaselined_skips"] = verdict.unbaselined
    report["baselined_skips_now_passing"] = verdict.now_passing
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", required=True, type=Path, help="tier2-report.json from the conftest")
    ap.add_argument("--baseline", required=True, type=Path, help="tests/integration/skip_baseline.json")
    ap.add_argument("--annotate-report", action="store_true",
                    help="write the verdict back into the report for the Discord embed")
    args = ap.parse_args(argv)

    try:
        baseline = load_baseline(args.baseline)
        skipped, passed = load_report(args.report)
    except InputError as ex:
        print(f"::error::{ex}")
        return EXIT_UNREADABLE

    verdict = compare(baseline, skipped, passed)
    print("\n".join(render(verdict, baseline, skipped)))
    if args.annotate_report:
        try:
            annotate(args.report, verdict)
        except (OSError, ValueError) as ex:
            print(f"WARNING: could not annotate {args.report}: {ex}")
    return EXIT_OK if verdict.ok else EXIT_UNBASELINED


if __name__ == "__main__":
    sys.exit(main())
