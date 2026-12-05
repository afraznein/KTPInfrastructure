"""The restart script's Discord posts are bounded in time.

The first post runs before the servers stop and after the monitor cron is
paused, so a relay that accepts and never answers would hold the whole
restart. Both helpers are run here against a `curl` stub that records how it
was called.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ktp-scheduled-restart.sh.example"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt",
                                reason="needs a POSIX bash")


def _helpers() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("send_discord_embed() {")
    end = text.index("# Pause Monitor Cron")
    return text[start:end]


def _run(tmp_path, call):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "curl.args"
    stub = bindir / "curl"
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "' + str(log) + '"\n', newline="\n")
    stub.chmod(0o755)
    script = "\n".join(['RELAY_URL=http://relay.invalid/x', 'EDIT_URL=http://relay.invalid/e',
                        'AUTH_SECRET=s', _helpers(), call])
    subprocess.run(["bash", "-c", script], check=True, timeout=30,
                   env=dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}"))
    return log.read_text().splitlines()


@pytest.mark.parametrize("call", [
    "send_discord_embed 1 t d 0 f",
    "edit_discord_embed 1 2 t d 0 f",
])
def test_each_post_carries_a_max_time(tmp_path, call):
    args = _run(tmp_path, call)
    assert "--max-time" in args, args
    assert 0 < int(args[args.index("--max-time") + 1]) <= 30
