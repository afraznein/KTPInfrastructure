#!/usr/bin/env python3
"""Decide whether a pull request can change what Tier 2 tests.

Tier 2 runs on one self-hosted runner on the data server, so every PR queued
behind it, including the ones that touch nothing the suite reads. This answers
the question on a hosted runner first. It fails toward running: an empty diff,
a git error, or an unreadable list all mean "run".

    tier2_relevance.py --base <sha> --head <sha> [--github-output <file>]
    tier2_relevance.py --paths a/b.py c/d.yml

Exit 0 with the decision printed; the workflow reads `skip_tier2=1` from
GITHUB_OUTPUT and treats anything else, including no output at all, as "run".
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base")
    ap.add_argument("--head")
    ap.add_argument("--paths", nargs="*")
    ap.add_argument("--github-output")
    args = ap.parse_args(argv)

    if args.paths is not None:
        paths = args.paths
    elif args.base and args.head:
        try:
            paths = changed_paths(args.base, args.head)
        except (subprocess.CalledProcessError, OSError) as exc:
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
