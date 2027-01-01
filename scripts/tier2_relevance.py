#!/usr/bin/env python3
"""Decide whether a pull request, or a push to main, can change what Tier 2 tests.

Tier 2 runs on one self-hosted runner on the data server, so every PR queued
behind it, including the ones that touch nothing the suite reads. This answers
the question on a hosted runner first. It fails toward running: an empty diff,
a git error, or an unreadable list all mean "run".

    tier2_relevance.py --base <sha> --head <sha> [--github-output <file>]
    tier2_relevance.py --push --base <before> --head <after> [--forced true]
    tier2_relevance.py --paths a/b.py c/d.yml

Exit 0 with the decision printed; the workflow reads `skip_tier2=1` from
GITHUB_OUTPUT and treats anything else, including no output at all, as "run".

--push asks the same question of the same lists, but only for a push that lands
one commit, directly or through one merge. A first push, a force push, several
commits or a history it cannot read runs the suite without looking at the paths.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

# Directories whose every file the suite loads, imports or builds from.
RELEVANT_PREFIXES = (
    "tests/integration/",
    "tests/smoke/",
    # Every tier2 helper, so a new one the workflow starts calling is covered before anyone lists it.
    "scripts/tier2",
)

# Single files. The scripts are the ones the workflow runs or the suite imports
# (runner_manifest via sys.path, amxx_version via `python3 -c`), plus
# stage-runner.py, which writes the manifest the suite asserts against.
RELEVANT_FILES = frozenset({
    ".github/workflows/tier2-integration.yml",
    "tests/__init__.py",
    "tests/conftest.py",
    "tests/source_anchors.py",
    "conftest.py",
    "pytest.ini",
    "pyproject.toml",
    "setup.cfg",
    "tox.ini",
    "scripts/tier2_relevance.py",
    "scripts/tier2_skip_baseline.py",
    "scripts/tier2-select-tree.sh",
    "scripts/tier2-require-sha.sh",
    "scripts/amxx_version.py",
    "scripts/runner_manifest.py",
    "scripts/post-tier2-result.py",
    "scripts/stage-runner.py",
})


def relevant(path: str) -> bool:
    path = path.strip().replace("\\", "/")
    return path in RELEVANT_FILES or path.startswith(RELEVANT_PREFIXES)


def decide(paths: list[str]) -> tuple[bool, list[str]]:
    """(run, the paths that made it run). An empty list runs: it may be a failed diff."""
    paths = [p.strip() for p in paths if p.strip()]
    if not paths:
        return True, []
    hits = [p for p in paths if relevant(p)]
    return bool(hits), hits


def changed_paths(base: str, head: str) -> list[str]:
    # --no-renames: a file moved OUT of tests/integration must show its old path too.
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", f"{base}...{head}"],
        check=True, capture_output=True, text=True,
    ).stdout
    return out.splitlines()


def _git_out(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def push_reason_to_run(before: str, after: str, forced: str = "") -> str:
    """Why this push must run whatever it touched, or "" when its diff may decide."""
    if forced.strip().lower() not in ("", "false"):
        return "force push"
    if not before.strip("0") or not after.strip("0"):
        return "no earlier commit to compare with"
    # Exactly one step along main, so the diff below is everything this push landed.
    if _git_out("rev-parse", "--verify", f"{after}^1") != before:
        return "the push is not one step on top of the previous tip"
    # Merge commits are not counted, so updating the branch from main is not a second change.
    landed = int(_git_out("rev-list", "--count", "--no-merges", f"{before}..{after}"))
    if landed != 1:
        return f"the push lands {landed} commits"
    return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base")
    ap.add_argument("--head")
    ap.add_argument("--paths", nargs="*")
    ap.add_argument("--github-output")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--forced", default="")
    args = ap.parse_args(argv)

    if args.paths is not None:
        paths = args.paths
    elif args.push or (args.base and args.head):
        try:
            if args.push:
                reason = push_reason_to_run(args.base or "", args.head or "", args.forced)
                if reason:
                    print(f"{reason}; running Tier 2.")
                    return 0
            paths = changed_paths(args.base, args.head)
        except (subprocess.CalledProcessError, OSError, ValueError) as exc:
            print(f"::warning::could not diff {args.base}...{args.head} ({exc}); running Tier 2.")
            return 0
    else:
        ap.error("give --paths, or both --base and --head")

    run, hits = decide(paths)
    if run:
        why = ", ".join(hits[:10]) if hits else "empty diff"
        print(f"Tier 2 relevant ({len(hits)} of {len(paths)} files): {why}")
        return 0
    print(f"::notice::None of the {len(paths)} changed files can affect Tier 2; "
          "the integration job will pass on a hosted runner without the self-hosted one.")
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("skip_tier2=1\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
