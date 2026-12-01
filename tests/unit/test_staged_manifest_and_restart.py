"""The nightly swap refuses a staged file that is not what was staged, and the
restart reports its own failures.

`stage-wave.py` writes `serverfiles/.ktp-staged.md5` on each instance it stages
to, one `md5  path` line per artifact. The swap in the restart script checks
every `.new` against its line and leaves a mismatching one unswapped through the
existing swap-failure path; no manifest, or no line, swaps as before and says so.

The restart itself used to exit 0 with every server down, and to post nothing at
all when its first Discord post had failed (the final status was only ever an
edit of that post). And its extension-loader check read a fixed 80-line tail,
so a reply could scroll out under start-up output -- or an older run's reply
could answer for this one.

Sections of the tracked `ktp-scheduled-restart.sh.example` are extracted by
anchor and run against fixture trees; nothing restarts anything.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.source_anchors import HASH, code_text
from tests.unit.stage_harness import MODULE, MODULES, harness, load, md5  # noqa: F401

sw = load("stage_wave_manifest", "stage-wave.py")
RESTART = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "scripts", "ktp-scheduled-restart.sh.example")
MANIFEST = ".ktp-staged.md5"
PLUGINS = "serverfiles/dod/addons/ktpamx/plugins"


@pytest.fixture(scope="module")
def body():
    with open(RESTART, encoding="utf-8") as fh:
        return code_text(fh.read(), flavour=HASH, origin="ktp-scheduled-restart.sh.example")


def run_section(body, cwd: Path, start, end, prelude, epilogue=""):
    script = cwd / "_section.sh"
    with open(script, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("HOME=$(pwd)\nlog() { echo \"[t] $1\"; }\n" + prelude + "\n")
        fh.write(body.body(start, end))
        fh.write("\n" + epilogue)
    return subprocess.run([os.environ.get("KTP_TEST_BASH", "bash"), "_section.sh"], cwd=cwd,
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=120)


# -- stage-wave writes the manifest ---------------------------------------------------

def manifest_lines(h, hk, port):
    p = h.fleet.instance(hk, port) / "serverfiles" / MANIFEST
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else None


def test_a_stage_writes_one_line_per_artifact_per_instance(harness):
    assert harness.main("--hosts", "denver", *harness.stage_args()) == 0
    for p in range(27015, 27020):
        assert manifest_lines(harness, "denver", p) == [
            f"{harness.md5}  dod/addons/ktpamx/modules/{MODULE}"]


def test_a_stage_keeps_a_staged_line_drops_a_spent_one_and_replaces_its_own(harness):
    harness.fleet.write("denver", 27015, "serverfiles/engine_i486.so.new", b"engine")
    man = harness.fleet.instance("denver", 27015) / "serverfiles" / MANIFEST
    man.write_text(f"{'a' * 32}  engine_i486.so\n{'b' * 32}  dod/addons/ktpamx/modules/{MODULE}\n"
                   f"{'c' * 32}  dod/addons/ktpamx/plugins/swapped-long-ago.amxx\n",
                   encoding="utf-8", newline="\n")
    assert harness.main("--hosts", "denver", *harness.stage_args("--allow-existing-new")) == 0
    assert manifest_lines(harness, "denver", 27015) == [
        f"{'a' * 32}  engine_i486.so", f"{harness.md5}  dod/addons/ktpamx/modules/{MODULE}"]


def test_unstage_drops_its_manifest_line(harness):
    assert harness.main("--hosts", "denver", *harness.stage_args()) == 0
    (wave,) = harness.waves()
    assert harness.main("--unstage", wave["wave_id"], "--reason", "r") == 0
    assert manifest_lines(harness, "denver", 27018) == []


def test_manifest_paths_are_relative_to_serverfiles():
    assert sw.manifest_rel("serverfiles", "engine_i486.so") == "engine_i486.so"
    assert sw.manifest_rel(PLUGINS, "x.amxx") == "dod/addons/ktpamx/plugins/x.amxx"


# -- the swap checks it ------------------------------------------------------------------

SWAP_START = 'log "Checking for staged .new files..."'
SWAP_END = "# Start All Servers"
SWAP_PRELUDE = "PORTS=(27015)\nWARMUP_PRESENT=0"
SWAP_EPILOGUE = 'echo "RESULT swapped=$SWAP_COUNT failed=$SWAP_FAILED"\n'


def swap(body, home):
    r = run_section(body, home, SWAP_START, SWAP_END, SWAP_PRELUDE, SWAP_EPILOGUE)
    assert r.returncode == 0, r.stderr
    res = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")][-1]
    return r.stdout, dict(kv.split("=", 1) for kv in res.split()[1:])


def put(home, rel, data):
    p = home / "dod-27015" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_a_matching_file_swaps_and_the_spent_manifest_goes(body, tmp_path):
    put(tmp_path, f"{PLUGINS}/a.amxx.new", b"good")
    put(tmp_path, f"serverfiles/{MANIFEST}", f"{md5(b'good')}  dod/addons/ktpamx/plugins/a.amxx\n".encode())
    _out, res = swap(body, tmp_path)
    assert res == {"swapped": "1", "failed": "0"}
    assert (tmp_path / f"dod-27015/{PLUGINS}/a.amxx").read_bytes() == b"good"
    assert not (tmp_path / f"dod-27015/serverfiles/{MANIFEST}").exists()


def test_a_mismatching_file_is_refused_and_left_in_place(body, tmp_path):
    put(tmp_path, f"{PLUGINS}/a.amxx", b"live")
    put(tmp_path, f"{PLUGINS}/a.amxx.new", b"truncat")
    put(tmp_path, f"{PLUGINS}/b.amxx.new", b"fine")
    put(tmp_path, f"serverfiles/{MANIFEST}",
        f"{md5(b'truncated')}  dod/addons/ktpamx/plugins/a.amxx\n"
        f"{md5(b'fine')}  dod/addons/ktpamx/plugins/b.amxx\n".encode())
    out, res = swap(body, tmp_path)
    assert res == {"swapped": "1", "failed": "1"}
    assert "REFUSED: a.amxx.new" in out and "UNSWAPPED" in out
    assert (tmp_path / f"dod-27015/{PLUGINS}/a.amxx").read_bytes() == b"live"
    assert (tmp_path / f"dod-27015/{PLUGINS}/a.amxx.new").exists()
    assert (tmp_path / f"dod-27015/serverfiles/{MANIFEST}").exists()


def test_no_manifest_swaps_as_before_and_says_so(body, tmp_path):
    put(tmp_path, f"{PLUGINS}/a.amxx.new", b"x")
    put(tmp_path, "serverfiles/engine_i486.so.new", b"y")
    out, res = swap(body, tmp_path)
    assert res == {"swapped": "2", "failed": "0"}
    assert out.count(f"no {MANIFEST} - swapping unchecked") == 1


def test_a_file_without_a_line_swaps_unchecked_and_says_so(body, tmp_path):
    put(tmp_path, "serverfiles/engine_i486.so.new", b"y")
    put(tmp_path, f"serverfiles/{MANIFEST}", f"{'c' * 32}  dod/addons/ktpamx/plugins/z.amxx\n".encode())
    out, res = swap(body, tmp_path)
    assert res == {"swapped": "1", "failed": "0"}
    assert "engine_i486.so.new has no line" in out


def test_a_staged_wave_swaps_cleanly_end_to_end(body, harness):
    """What stage-wave writes is what the swap accepts."""
    assert harness.main("--hosts", "denver", "--ports", "27018", *harness.stage_args()) == 0
    home = harness.fleet.home("denver")
    r = run_section(body, home, SWAP_START, SWAP_END, "PORTS=(27018)\nWARMUP_PRESENT=0",
                    SWAP_EPILOGUE)
    assert "RESULT swapped=1 failed=0" in r.stdout, r.stdout + r.stderr
    assert md5((home / f"dod-27018/{MODULES}/{MODULE}").read_bytes()) == harness.md5


# -- the restart reports its failures -------------------------------------------------------

FINAL_START = 'log "Updating Discord messages with final status..."'
FINAL_END = 'log "Scheduled restart complete.'
FINAL_PRELUDE = """\
send_discord_embed() { echo "SEND $1 $2" >> calls.txt; echo "new-msg-id"; }
edit_discord_embed() { echo "EDIT $1 $2 $3" >> calls.txt; }
FINAL_TITLE=done; FINAL_DESC=d; FINAL_COLOR=1; SERVER_NAME=s; FOOTER_TIMESTAMP=t
CHANNEL_KTP=111; CHANNEL_EXTERNAL=222
"""


@pytest.mark.parametrize("ktp,ext,want", [
    ("m1", "m2", ["EDIT 111 m1 done", "EDIT 222 m2 done"]),
    ("", "m2", ["SEND 111 done", "EDIT 222 m2 done"]),
    ("", "", ["SEND 111 done", "SEND 222 done"]),
])
def test_the_final_status_is_posted_new_when_there_is_nothing_to_edit(body, tmp_path, ktp, ext, want):
    r = run_section(body, tmp_path, FINAL_START, FINAL_END,
                    FINAL_PRELUDE + f'MSG_ID_KTP="{ktp}"; MSG_ID_EXT="{ext}"')
    assert r.returncode == 0, r.stderr
    calls = tmp_path / "calls.txt"
    assert (calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []) == want


TAIL_PRELUDE = "SWAP_FAILED={swap}; RUNNING={run}; EXPECTED_RUNNING=5"


@pytest.mark.parametrize("swap_failed,running,code", [(0, 5, 0), (0, 3, 1), (0, 0, 1), (1, 5, 1)])
def test_the_exit_code_reports_servers_that_did_not_start(body, tmp_path, swap_failed, running, code):
    text = str(body)
    tail = text[text.index(FINAL_END):]
    script = tmp_path / "_tail.sh"
    script.write_text("log() { :; }\n" + TAIL_PRELUDE.format(swap=swap_failed, run=running) + "\n"
                      + tail, encoding="utf-8", newline="\n")
    r = subprocess.run([os.environ.get("KTP_TEST_BASH", "bash"), "_tail.sh"], cwd=tmp_path,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == code, r.stderr


EXT_START = 'log "Checking KTP extension loader (ktp_extension_loaded, .928+)..."'
EXT_END = "# Stale curl socket-map sweep"
EXT_EPILOGUE = 'echo "RESULT failed=[${EXT_FAILED_PORTS# }]"\n'


def ext_check(body, home: Path, old_log: str, reply: str | None, after: int = 0):
    """27015's console already holds `old_log`; `send` appends `reply` if given,
    then `after` more lines of start-up output."""
    inst = home / "dod-27015"
    (inst / "log/console").mkdir(parents=True)
    console = inst / "log/console/dodserver-console.log"
    console.write_text(old_log, encoding="utf-8", newline="\n")
    line = f'"ktp_extension_loaded" is "{reply}"' if reply is not None else ""
    server = inst / "dodserver"
    server.write_text("#!/bin/bash\n"
                      f"[ -n '{line}' ] && printf '%s\\n' '{line}' >> log/console/dodserver-console.log\n"
                      f"for i in $(seq {after}); do echo \"L startup $i\"; done"
                      " >> log/console/dodserver-console.log\n"
                      "exit 0\n", encoding="utf-8", newline="\n")
    os.chmod(server, 0o755)
    r = run_section(body, home, EXT_START, EXT_END, "PORTS=(27015)\nsleep() { :; }", EXT_EPILOGUE)
    assert r.returncode == 0, r.stderr
    return r.stdout


START_SPAM = "".join(f"L 12/01/2026 - 03:00:{i % 60:02d}: startup line {i}\n" for i in range(200))


def test_an_older_runs_reply_does_not_answer_for_this_one(body, tmp_path):
    out = ext_check(body, tmp_path, '"ktp_extension_loaded" is "1"\n', None)
    assert "no reply since the query" in out
    assert "ktp_extension_loaded=1 OK" not in out


def test_a_failed_loader_is_caught_under_a_busy_console(body, tmp_path):
    out = ext_check(body, tmp_path, '"ktp_extension_loaded" is "1"\n' + START_SPAM, "0",
                    after=120)
    assert "RESULT failed=[27015]" in out


def test_a_healthy_loader_after_an_old_failure_reads_ok(body, tmp_path):
    out = ext_check(body, tmp_path, '"ktp_extension_loaded" is "0"\n', "2")
    assert "ktp_extension_loaded=2 OK" in out
    assert "RESULT failed=[]" in out
