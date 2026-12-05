"""Regression tests for scripts/fleet-audit-gate.sh.

The gate decides whether a weekly audit wakes a human (via the model that
writes for one). Its previous form lived inside fleet-audit.yml, untested, and
its restart-drift leg fired on the script's nonzero exit -- which is the normal
state whenever the tracked .example runs ahead of the fleet. Every run triaged;
every triage said "known, no action". These tests pin the replacement:
restart-drift is news when it CHANGES, not while it persists.

Nothing here touches a host. Each test lays the three collect outputs in
tmp_path and points KTP_GATE_STATE_DIR at a sibling directory.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

GATE = Path(__file__).parents[2] / "scripts" / "fleet-audit-gate.sh"
# CI runs plain bash; on a Windows workstation "bash" resolves to WSL's, which
# cannot see these paths -- point KTP_TEST_BASH at Git Bash there.
BASH = os.environ.get("KTP_TEST_BASH", "bash")

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")

CLEAN_STDOUT = "Snapshotting 5 hosts in parallel...\nRepo-drift delta vs last run: +0 new, -0 resolved\n"
CLEAN_REPORT = "dod-27015: parse=OK oldtype=disabled samesocket=armed duppid=armed\n"
CLEAN_DRIFT = "\nhosts reached: 5/5  clean: 5  drifted: 0\n"

# What the fleet actually reported on 2026-09-15: the .example ahead of every
# host. True, known, and not news on the second sighting.
KNOWN_DRIFT = (
    "Atlanta:\n  DRIFT: /home/dodserver/ktp-scheduled-restart.sh DIVERGES from scripts/ktp-scheduled-restart.sh.example (compared with secret values masked)\n"
    "Dallas:\n  DRIFT: /home/dodserver/ktp-scheduled-restart.sh DIVERGES from scripts/ktp-scheduled-restart.sh.example (compared with secret values masked)\n"
    "\nhosts reached: 5/5  clean: 3  drifted: 2\n"
)


CLEAN_DISTRIBUTE = (
    "# Distribute-tree drift\n\n"
    "No divergence: every watched path matches on every target.\n\n"
    "targets reached: 24/24  paths with drift: 0  per-instance hazards: 0\n"
)

# The shape the tree actually had on 2026-09-28: long-standing source-vs-fleet
# divergence, plus one file carrying per-instance data that nothing declares.
# Known on the second sighting -- except the hazard, which is a level by design.
STANDING_DISTRIBUTE = (
    "DRIFT: configs/ktpbasic.cfg shape=uniform targets=24 src=0123456789abcdef\n"
    "DRIFT: configs/servernamedefault.cfg shape=per-instance targets=24 src=fedcba9876543210\n"
    "targets reached: 24/24  paths with drift: 2  per-instance hazards: 1\n"
)

CLEAN_CONFIG_KEY = (
    "No key drift: every compared key agrees with the source on every instance "
    "compared.\n\n"
    "instances compared: 24/24  paths compared: 100/100  keys compared: 34612  "
    "findings: 0  inconclusive: 0  nothing-to-compare: 0  "
    "excluded-everywhere: 0\n"
)

# The shape the fleet actually had on 2026-10-01: plugins.ini loading a plugin
# the source does not list, and mp_clan_readyrestart set in source map configs
# and on no instance. Known on the second sighting.
STANDING_CONFIG_KEY = (
    "KEYDRIFT: addons/ktpamx/configs/plugins.ini key=ktphudobserver.amxx "
    "kind=source-missing shape=uniform instances=24\n"
    "KEYDRIFT: configs/ktp_anzio.cfg key=mp_clan_readyrestart "
    "kind=instance-missing shape=uniform instances=24\n"
    "instances compared: 24/24  paths compared: 97/100  keys compared: 34612  "
    "findings: 2  inconclusive: 0  nothing-to-compare: 4\n"
)


CLEAN_STATIC = (
    "MATCH           sites/netcode/index.html  https://fastdl.ktpdod.com/netcode/  "
    "a5d69f0c00000000000000000000000a\n"
    "MATCH           sites/fastdl/index.html  https://fastdl.ktpdod.com/  "
    "d7702dab00000000000000000000000b\n"
    "pages reached: 2/2\n"
)

# A merged page fix that was never copied to the box.
DRIFTED_STATIC = (
    "DRIFT           sites/netcode/index.html  https://fastdl.ktpdod.com/netcode/  "
    "tracked a5d69f0c00000000000000000000000a, served f9615c5600000000000000000000000c\n"
    "MATCH           sites/fastdl/index.html  https://fastdl.ktpdod.com/  "
    "d7702dab00000000000000000000000b\n"
    "pages reached: 2/2\n"
)

# One page could not be fetched; the other still got a verdict.
BLIND_STATIC = (
    "COULD NOT LOOK  sites/netcode/index.html  https://fastdl.ktpdod.com/netcode/  "
    "URLError: timed out\n"
    "MATCH           sites/fastdl/index.html  https://fastdl.ktpdod.com/  "
    "d7702dab00000000000000000000000b\n"
    "pages reached: 1/2\n"
)


def _coverage(text, marker):
    m = re.search(marker + r" (\d+)/(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _exit_status(kind, text):
    """The status the real check exits with for this output, per the standard:
    0 clean, 1 finding, 2 could not look (unreachable, partial, did not finish)."""
    if text is None:
        return 2
    if kind == "audit":
        cov = _coverage(text, "hosts reached:")
        if cov is None or cov[0] != cov[1]:
            return 2
        return 0
    if kind == "restart":
        cov = _coverage(text, "hosts reached:")
        if cov is None or cov[0] != cov[1] or "UNREACHABLE" in text:
            return 2
        return 1 if "DRIFT:" in text else 0
    if kind == "static":
        cov = _coverage(text, "pages reached:")
        if cov is None or cov[0] != cov[1]:
            return 2
        return 1 if re.search(r"^DRIFT ", text, re.M) else 0
    if kind == "distribute":
        cov = _coverage(text, "targets reached:")
        if cov is None or cov[0] != cov[1] or "Unreachable:" in text:
            return 2
        return 1 if "DRIFT:" in text else 0
    cov = _coverage(text, "instances compared:")
    if cov is None or cov[0] != cov[1] or "KEYDRIFT-UNREACHABLE:" in text:
        return 2
    if re.search(r"^KEYDRIFT:", text, re.M):
        return 1
    if "CHECK DID NOT RUN" in text:
        return 2
    inconclusive = re.search(r"inconclusive: (\d+)", text)
    ruled = re.search(r"ruled-excluded: (\d+)", text)
    if not inconclusive or not int(inconclusive.group(1)):
        return 0
    return 3 if ruled and ruled.group(1) == inconclusive.group(1) else 2


RC_FILES = {"audit": "audit.rc", "restart": "restart-drift.rc",
            "distribute": "distribute-drift.rc", "config_key": "config-key-drift.rc",
            "static": "static-pages.rc"}


def _lay(work: Path, stdout=CLEAN_STDOUT, report=CLEAN_REPORT, drift=CLEAN_DRIFT,
         health="fresh", distribute=CLEAN_DISTRIBUTE,
         config_key=CLEAN_CONFIG_KEY, static=CLEAN_STATIC, audit_reached="5/5",
         rc=None) -> None:
    """`rc` overrides a check's recorded exit status: {"restart": 0}, or None as
    the value for a status file that was never written. `health` defaults to a
    fresh document with nothing open; None leaves no health-state.json at all."""
    work.mkdir(parents=True, exist_ok=True)
    if audit_reached is not None:
        stdout += "hosts reached: %s\n" % audit_reached
    statuses = {"audit": _exit_status("audit", stdout),
                "restart": _exit_status("restart", drift),
                "distribute": _exit_status("distribute", distribute),
                "config_key": _exit_status("config_key", config_key),
                "static": _exit_status("static", static)}
    statuses.update(rc or {})
    for kind, name in RC_FILES.items():
        f = work / name
        if statuses[kind] is None:
            if f.exists():
                f.unlink()
        else:
            f.write_text("%d\n" % statuses[kind], newline="\n")
    (work / "audit-stdout.txt").write_text(stdout, newline="\n")
    (work / "audit-report.md").write_text(report, newline="\n")
    (work / "restart-drift.txt").write_text(drift, newline="\n")
    dd = work / "distribute-drift.txt"
    if distribute is not None:
        dd.write_text(distribute, newline="\n")
    elif dd.exists():
        dd.unlink()
    ck = work / "config-key-drift.txt"
    if config_key is not None:
        ck.write_text(config_key, newline="\n")
    elif ck.exists():
        ck.unlink()
    sp = work / "static-pages.txt"
    if static is not None:
        sp.write_text(static, newline="\n")
    elif sp.exists():
        sp.unlink()
    hs = work / "health-state.json"
    if health == "fresh":
        health = _health({})
    if health is not None:
        hs.write_text(json.dumps(health), newline="\n")
    elif hs.exists():
        hs.unlink()


def _run(work: Path, state: Path) -> dict:
    state.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        [BASH, GATE.as_posix()], cwd=work, capture_output=True, text=True, timeout=60,
        env=dict(os.environ, KTP_GATE_STATE_DIR=state.as_posix()),
    )
    assert r.returncode == 0, r.stderr
    out = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    assert set(out) == {"needs_triage", "reason"}, r.stdout
    return out


def test_clean_first_run_is_quiet_and_seeds_state(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work)
    out = _run(work, state)
    assert out["needs_triage"] == "false"
    assert out["reason"] == "Nothing new."
    assert (state / "ktp-restart-drift-ci.txt").exists()


def test_persistent_known_drift_is_not_news(tmp_path):
    """The .example ahead of the fleet, two weeks running: quiet both times.
    First run has no baseline and must not triage everything at once; second
    run sees no change."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, drift=KNOWN_DRIFT)
    assert _run(work, state)["needs_triage"] == "false"
    _lay(work, drift=KNOWN_DRIFT)
    out = _run(work, state)
    assert out["needs_triage"] == "false", out


def test_new_divergence_is_news(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, drift=KNOWN_DRIFT)
    _run(work, state)
    _lay(work, drift=KNOWN_DRIFT.replace("hosts reached: 5/5  clean: 3  drifted: 2",
                                         "hosts reached: 5/5  clean: 2  drifted: 3")
         .replace("Dallas:", "Denver:\n  DRIFT: /home/dodserver/status.sh is ABSENT\nDallas:"))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "changed since last run" in out["reason"]


def test_resolution_is_also_news(tmp_path):
    """Drift going away is a change worth a line -- it is how a redeploy gets
    confirmed without anyone re-deriving it by hand."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, drift=KNOWN_DRIFT)
    _run(work, state)
    _lay(work, drift=CLEAN_DRIFT)
    assert _run(work, state)["needs_triage"] == "true"


def test_unreachable_detail_text_is_not_a_change(tmp_path):
    """Two identical outages carry different redacted exception text. Only the
    host and exception class count."""
    work, state = tmp_path / "w", tmp_path / "s"
    a = "Chicago: UNREACHABLE (TimeoutError) timed out after 15s to [redacted]\n\nhosts reached: 4/5  clean: 4  drifted: 0\n"
    b = "Chicago: UNREACHABLE (TimeoutError) connect attempt 2 failed [redacted]\n\nhosts reached: 4/5  clean: 4  drifted: 0\n"
    _lay(work, drift=a)
    _run(work, state)
    _lay(work, drift=b)
    out = _run(work, state)
    assert "changed since last run" not in out["reason"]
    # The outage itself is a level: a sweep that missed a host could not look.
    assert out["needs_triage"] == "true"
    assert "Restart-drift check could not reach every host (4/5 reached)" in out["reason"]


def test_restart_drift_not_completing_is_always_news(tmp_path):
    """No 'hosts reached' summary means the instrument broke, not that the
    fleet drifted. That never goes quiet, baseline or not."""
    work, state = tmp_path / "w", tmp_path / "s"
    broken = "ERROR: paramiko not installed (pip3 install paramiko)\n"
    _lay(work, drift=broken)
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "did not complete" in out["reason"]
    _lay(work, drift=broken)
    assert _run(work, state)["needs_triage"] == "true"


def test_new_repo_drift_is_news(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, stdout="Repo-drift delta vs last run: +5 new, -5 resolved\n")
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "5 new repo-drift" in out["reason"]


def test_monitor_fault_is_news_on_the_first_run(tmp_path):
    """No state involved: an armed old-type check kills live servers and must
    surface the first time it is seen."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, report="dod-27016: parse=OK oldtype=armed samesocket=armed duppid=armed\n")
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "monitor patch fault" in out["reason"]


def test_reasons_accumulate(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, stdout="Repo-drift delta vs last run: +1 new, -0 resolved\n",
         report="dod-27015: parse=BROKEN oldtype=? samesocket=? duppid=?\n")
    out = _run(work, state)
    assert "1 new repo-drift" in out["reason"] and "monitor patch fault" in out["reason"]


# --- long-open health items, and a health check that stopped writing ---------

def _ts(delta: timedelta) -> str:
    return (datetime.now() - delta).strftime("%Y-%m-%d %H:%M:%S")


def _health(items: dict, updated_ago=timedelta(minutes=20)) -> dict:
    return {"updated_at": _ts(updated_ago), "down": list(items),
            "since": {k: _ts(v) for k, v in items.items()}, "detail": {}}


def test_a_fresh_health_item_is_the_channels_job_not_ours(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health=_health({"failed-unit:x.service": timedelta(hours=5)}))
    assert _run(work, state)["needs_triage"] == "false"


def test_an_item_open_for_days_fires_and_names_itself(tmp_path):
    """ktp-identity-reconcile sat failed ten days after its one Discord post.
    Age, not presence, is the signal."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health=_health({"failed-unit:ktp-identity-reconcile.service": timedelta(days=10),
                               "disk-growth:/": timedelta(hours=2)}))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "1 health item(s) open over 3d" in out["reason"]
    assert "ktp-identity-reconcile.service (10d)" in out["reason"]
    assert "disk-growth" not in out["reason"]


def test_it_nags_weekly_until_closed(tmp_path):
    """Unlike the restart-drift leg this one is a level, on purpose: the triage
    comments on the one open issue, and an item that is still open next week
    still has nobody on it."""
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(2):
        _lay(work, health=_health({"failed-unit:x.service": timedelta(days=4)}))
        assert _run(work, state)["needs_triage"] == "true"


def test_a_health_check_that_stopped_writing_is_news(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health=_health({}, updated_ago=timedelta(hours=9)))
    out = _run(work, state)
    assert out["needs_triage"] == "true" and "has not written for 9h" in out["reason"]


def test_pre_since_state_is_quiet(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health={"updated_at": _ts(timedelta(minutes=5)), "down": ["x"]})   # no since map
    assert _run(work, state) == {"needs_triage": "false", "reason": "Nothing new."}


@pytest.mark.parametrize("body, said", [
    (None, "missing"),                  # the source file was gone
    ("", "unreadable or empty"),        # the collect step's degrade value
    ("{}", "empty"),                    # what the collect step used to write
    ("not json", "unreadable"),
    ('{"down": []}', "no readable updated_at"),
])
def test_a_health_state_the_gate_cannot_read_is_news_every_run(tmp_path, body, said):
    """The leg that watches the watcher used to read a lost state file as
    "Nothing new" -- silent exactly when the health check lost its state. A
    level, like the long-open leg: it fires on every run until fixed."""
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(2):
        _lay(work, health=None)
        if body is not None:
            (work / "health-state.json").write_text(body, newline="\n")
        out = _run(work, state)
        assert out["needs_triage"] == "true", out
        assert said in out["reason"] and "Nothing new." not in out["reason"], out


def test_threshold_is_tunable(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health=_health({"failed-unit:x.service": timedelta(days=2)}))
    assert _run(work, state)["needs_triage"] == "false"
    os.environ["KTP_GATE_LONG_OPEN_DAYS"] = "1"
    try:
        assert _run(work, state)["needs_triage"] == "true"
    finally:
        del os.environ["KTP_GATE_LONG_OPEN_DAYS"]


# --- the age is the FAULT's, not this estate's first sighting of it -----------
# `since` is stamped by the run that first saw an item, so a fault older than
# the producer watching it reads as new -- and under-counting is the direction
# that keeps a fault below this gate forever.

def _aged(items: dict, updated_ago=timedelta(minutes=20)) -> dict:
    """items: key -> (detected_ago, fault_ago | None)."""
    doc = {"updated_at": _ts(updated_ago), "down": list(items),
           "since": {k: _ts(v[0]) for k, v in items.items()}, "detail": {},
           "fault_since": {k: _ts(v[1]) for k, v in items.items() if v[1]}}
    return doc


def test_a_fault_older_than_its_watcher_is_aged_from_the_fault(tmp_path):
    """The measured case: stamped 2026-09-17 because `systemctl --failed` only
    became a producer on 09-16, for a unit that failed on 09-08. Four days
    against a three-day gate, for thirteen days of outage."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health=_aged({"failed-unit:ktp-identity-reconcile.service":
                             (timedelta(days=4, hours=14), timedelta(days=13, hours=6))}))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    # Both numbers: the age decides, the detection date explains the silence.
    assert "ktp-identity-reconcile.service (13d, first seen 4d ago)" in out["reason"]


def test_a_fault_under_the_gate_by_detection_alone_still_fires(tmp_path):
    """The failure this change exists for. Detected yesterday, broken for two
    weeks: every threshold keyed on `since` stays quiet, indefinitely."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health=_aged({"failed-unit:x.service":
                             (timedelta(hours=20), timedelta(days=14))}))
    out = _run(work, state)
    assert out["needs_triage"] == "true" and "(14d, first seen 0d ago)" in out["reason"]
    # ...and is silent without the onset, which is exactly the bug.
    _lay(work, health=_aged({"failed-unit:x.service": (timedelta(hours=20), None)}))
    assert _run(work, state)["needs_triage"] == "false"


def test_an_absent_onset_falls_back_rather_than_reading_as_age_zero(tmp_path):
    """Sparse by design: most item classes have no durable onset signal. An
    absent entry must mean "nothing knows", never "not a fault"."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, health=_aged({"failed-unit:x.service": (timedelta(days=9), None)}))
    out = _run(work, state)
    assert out["needs_triage"] == "true" and "x.service (9d)" in out["reason"]
    assert "first seen" not in out["reason"]


def test_a_junk_onset_does_not_take_the_item_out_of_the_reckoning(tmp_path):
    """An unparseable `fault_since` degrades to `since`; it must not swallow
    the item, which would turn a bad field into a silent gate."""
    work, state = tmp_path / "w", tmp_path / "s"
    doc = _aged({"failed-unit:x.service": (timedelta(days=9), None)})
    doc["fault_since"] = {"failed-unit:x.service": "not a timestamp"}
    _lay(work, health=doc)
    assert _run(work, state)["needs_triage"] == "true"


# --------------------------------------------------------- distribute-tree leg
def test_clean_distribute_tree_is_quiet(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work)
    assert _run(work, state)["needs_triage"] == "false"


def test_standing_distribute_drift_is_not_news_twice_but_its_hazard_is(tmp_path):
    """The transition leg goes quiet on the second sighting; the per-instance
    hazard leg does not, and that asymmetry is the point of having both."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, distribute=STANDING_DISTRIBUTE)
    first = _run(work, state)
    second = _run(work, state)
    assert "changed since last run" not in second["reason"]
    assert "undeclared per-instance data" in first["reason"]
    assert "undeclared per-instance data" in second["reason"]
    assert second["needs_triage"] == "true"


def test_a_new_distribute_finding_is_news(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    hazardless = STANDING_DISTRIBUTE.replace(
        "DRIFT: configs/servernamedefault.cfg shape=per-instance targets=24 src=fedcba9876543210\n", ""
    ).replace("paths with drift: 2  per-instance hazards: 1",
              "paths with drift: 1  per-instance hazards: 0")
    _lay(work, distribute=hazardless)
    assert _run(work, state)["needs_triage"] == "false"      # baseline seeded, hazard-free
    _lay(work, distribute=hazardless + "DRIFT: addons/ktpamx/configs/ktp.ini shape=uniform targets=24 src=aaaabbbbccccdddd\n")
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Distribute-tree drift changed since last run" in out["reason"]


def test_a_distribute_check_that_did_not_finish_is_always_news(tmp_path):
    """A sweep that died renders identically to a clean fleet. The completion
    marker is what tells them apart."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, distribute="Traceback (most recent call last):\nOSError\n")
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Distribute-drift check did not complete" in out["reason"]


def test_a_missing_distribute_report_is_news_not_silence(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, distribute=None)
    assert "Distribute-drift check did not complete" in _run(work, state)["reason"]


# ------------------------------------------------------------ config-key leg
def test_clean_config_key_drift_is_quiet(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work)
    assert _run(work, state)["needs_triage"] == "false"


def test_standing_config_key_drift_is_not_news_on_any_run(tmp_path):
    """Same transition rule as the distribute leg, and for the same reason:
    this fleet carries long-standing source-vs-instance divergence, and
    reporting the level weekly would make the report wallpaper.

    Quiet on the FIRST run too, deliberately -- there is no baseline to differ
    from, and the alternative is triaging every standing item at once on run
    one. The level legs below are what stay loud; this one waits for a change.
    """
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=STANDING_CONFIG_KEY)
    first = _run(work, state)
    second = _run(work, state)
    for out in (first, second):
        assert out["needs_triage"] == "false"
        assert "changed since last run" not in out["reason"]


def test_a_new_config_key_finding_is_news(tmp_path):
    """The August 2026 shape: a key that was on all 24 stops being in the
    source. This is the leg that would have woken someone in that window."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work)
    assert _run(work, state)["needs_triage"] == "false"      # baseline seeded, clean
    _lay(work, config_key=(
        "KEYDRIFT: addons/ktpamx/configs/discord.ini key=discord_channel_id_default "
        "kind=source-missing shape=uniform instances=24\n"
        "instances compared: 24/24  paths compared: 100/100  keys compared: 34612  "
        "findings: 1  inconclusive: 0  nothing-to-compare: 0\n"))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Config key drift changed since last run" in out["reason"]


def test_a_partial_config_key_sweep_is_news_every_run(tmp_path):
    """A level, not a transition. A sweep that reached 19 of 24 and found
    nothing renders identically to a clean fleet, which is precisely how the
    discord.ini revert stayed invisible for six weeks."""
    work, state = tmp_path / "w", tmp_path / "s"
    partial = CLEAN_CONFIG_KEY.replace("instances compared: 24/24",
                                       "instances compared: 19/24")
    _lay(work, config_key=partial)
    first = _run(work, state)
    second = _run(work, state)
    for out in (first, second):
        assert out["needs_triage"] == "true"
        assert "reached only 19 of 24 instances" in out["reason"]


def test_an_uncompared_config_path_is_news_every_run(tmp_path):
    """Nothing was compared for it, which is not the same as it agreeing."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=CLEAN_CONFIG_KEY.replace("inconclusive: 0",
                                                   "inconclusive: 3"))
    first = _run(work, state)
    second = _run(work, state)
    for out in (first, second):
        assert out["needs_triage"] == "true"
        assert "3 config path(s) could not be compared" in out["reason"]


def test_the_reason_does_not_blame_the_parser_for_an_excluded_path(tmp_path):
    """`listip.cfg` parses fine. It is in the distributor's watch patterns and
    in `excludePatterns` on all 24 targets, so it is compared against nothing --
    and this leg called that "could not be parsed" for three weeks, pointing the
    operator at a malformed file that does not exist."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=CLEAN_CONFIG_KEY
         .replace("inconclusive: 0", "inconclusive: 3")
         .replace("excluded-everywhere: 0", "excluded-everywhere: 1"))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "3 config path(s) could not be compared" in out["reason"]
    assert "1 of those parse fine and are accepted by no target" in out["reason"]
    assert "could not be parsed" not in out["reason"]


def test_an_artifact_predating_the_excluded_field_still_reports_the_count(tmp_path):
    """The field is new. An older artifact must not silence the leg, and must
    not add a phantom "0 of those" clause either."""
    work, state = tmp_path / "w", tmp_path / "s"
    old = (CLEAN_CONFIG_KEY.replace("  excluded-everywhere: 0", "")
           .replace("inconclusive: 0", "inconclusive: 3"))
    assert "excluded-everywhere" not in old
    _lay(work, config_key=old)
    out = _run(work, state)
    assert "3 config path(s) could not be compared" in out["reason"]
    assert "accepted by no target" not in out["reason"]


def test_a_swap_of_which_paths_are_uncompared_is_news(tmp_path):
    """One path gains a reader, another loses one, the COUNT does not move.
    Before the inconclusive lines were in the transition baseline this rendered
    byte-identically and the swap itself went unflagged."""
    work, state = tmp_path / "w", tmp_path / "s"
    before = CLEAN_CONFIG_KEY.replace(
        "No key drift",
        "KEYDRIFT-INCONCLUSIVE: addons/ktpamx/configs/grenade_loadout.ini "
        "sectioned INI\nNo key drift").replace("inconclusive: 0",
                                               "inconclusive: 1")
    after = before.replace("grenade_loadout.ini", "ktp_maps.ini")
    _lay(work, config_key=before)
    assert "changed since last run" not in _run(work, state)["reason"]
    _lay(work, config_key=before)
    assert "changed since last run" not in _run(work, state)["reason"]
    _lay(work, config_key=after)
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Config key drift changed since last run" in out["reason"]


def test_a_config_key_check_that_did_not_finish_is_always_news(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key="Traceback (most recent call last):\nOSError\n")
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Config-key-drift check did not complete" in out["reason"]


def test_a_missing_config_key_report_is_news_not_silence(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=None)
    assert "Config-key-drift check did not complete" in _run(work, state)["reason"]


# A path every target names in `excludePatterns` is the declared exception
# (ruled 2026-11-12), so it alone must not keep the weekly issue open. Anything
# else that could not be compared still fires, alone or beside one.
LISTIP_LINE = ("KEYDRIFT-INCONCLUSIVE: listip.cfg in the distributor's watch "
               "patterns but accepted by no target\n")


def _key(inconclusive, excluded, ruled, lines=""):
    return lines + (CLEAN_CONFIG_KEY
                    .replace("inconclusive: 0", "inconclusive: %d" % inconclusive)
                    .replace("excluded-everywhere: 0",
                             "excluded-everywhere: %d  ruled-excluded: %d"
                             % (excluded, ruled)))


def test_a_ruled_excluded_path_alone_is_not_news(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(2):
        _lay(work, config_key=_key(1, 1, 1, LISTIP_LINE))
        out = _run(work, state)
        assert out["needs_triage"] == "false", out
        assert out["reason"] == "Nothing new."


def test_an_unruled_uncompared_path_still_fires(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=_key(1, 0, 0))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "1 config path(s) could not be compared" in out["reason"]


def test_an_excluded_but_unruled_path_still_fires(tmp_path):
    """Accepted by no target through `includePatterns` alone: never declared."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=_key(1, 1, 0))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "1 config path(s) could not be compared" in out["reason"]
    assert "1 of those parse fine and are accepted by no target" in out["reason"]


def test_a_ruled_path_beside_an_unruled_one_still_fires_for_the_unruled(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=_key(2, 1, 1, LISTIP_LINE))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "1 config path(s) could not be compared" in out["reason"]
    assert "accepted by no target" not in out["reason"]


def test_a_ruled_count_that_is_not_a_subset_is_ignored(tmp_path):
    """A malformed headline must fire, not silence the leg."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, config_key=_key(2, 0, 2))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "2 config path(s) could not be compared" in out["reason"]


def test_a_path_becoming_ruled_is_news_once(tmp_path):
    """It stays in the transition baseline: a new exclusion is seen once."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work)
    assert _run(work, state)["needs_triage"] == "false"
    _lay(work, config_key=_key(1, 1, 1, LISTIP_LINE))
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Config key drift changed since last run" in out["reason"]
    _lay(work, config_key=_key(1, 1, 1, LISTIP_LINE))
    assert _run(work, state)["needs_triage"] == "false"


# ------------------------------------------- leg 12: the exit status decides
#
# The standard is 0 clean, 1 finding, anything else could not look. The gate
# reads each check's recorded status; the completion marker only cross-checks it.

CHECKS = [
    ("audit", "Fleet drift audit"),
    ("restart", "Restart-drift"),
    ("distribute", "Distribute-drift"),
    ("config_key", "Config-key-drift"),
    ("static", "Static-page"),
]


def test_every_check_exiting_clean_is_the_only_quiet_baseline(tmp_path):
    """Positive control for every negative below: 0 with full coverage is quiet."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, rc={kind: 0 for kind, _ in CHECKS})
    assert _run(work, state) == {"needs_triage": "false", "reason": "Nothing new."}


@pytest.mark.parametrize(("kind", "label"), CHECKS)
def test_a_finding_exit_is_not_a_could_not_look(tmp_path, kind, label):
    """Exit 1 is a verdict. It must not read as a broken instrument."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, rc={kind: 1})
    out = _run(work, state)
    assert label not in out["reason"], out


@pytest.mark.parametrize(("kind", "label"), CHECKS)
@pytest.mark.parametrize("status", [2, 3, 127, 139])
def test_a_could_not_look_child_is_never_read_as_a_pass(tmp_path, kind, label, status):
    """THE NEGATIVE CONTROL. The output on disk is the clean fixture, complete
    and reassuring, and the only thing that says otherwise is the exit status.
    The config-key check is the one case allowed to be quiet on 2, and only
    when its output names a ruled-excluded path -- which the clean fixture does
    not, so it must fire here too."""
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(2):                       # a level: no quieter the second time
        _lay(work, rc={kind: status})
        out = _run(work, state)
        assert out["needs_triage"] == "true", out
        assert label in out["reason"], out
        assert "Nothing new." not in out["reason"]


@pytest.mark.parametrize(("kind", "label"), CHECKS)
def test_a_check_that_recorded_no_status_never_ran(tmp_path, kind, label):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, rc={kind: None})
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "%s check did not complete (no exit status recorded)" % label in out["reason"]


@pytest.mark.parametrize(("kind", "label", "field"), [
    ("restart", "Restart-drift", "drift"),
    ("distribute", "Distribute-drift", "distribute"),
    ("config_key", "Config-key-drift", "config_key"),
    ("static", "Static-page", "static"),
])
@pytest.mark.parametrize("status", [0, 1])
def test_a_verdict_with_no_completion_line_is_a_loud_disagreement(
        tmp_path, kind, label, field, status):
    """Belt and braces: a check that says it looked must have printed that it did."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, rc={kind: status}, **{field: "Traceback (most recent call last):\nOSError\n"})
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "%s check exited %d but printed no completion line" % (label, status) in out["reason"]
    assert "exit code and output disagree" in out["reason"]


def test_an_audit_verdict_with_no_completion_line_is_a_loud_disagreement(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, audit_reached=None, rc={"audit": 0})
    out = _run(work, state)
    assert "Fleet drift audit check exited 0 but printed no completion line" in out["reason"]


@pytest.mark.parametrize("status", [0, 1])
def test_a_verdict_over_a_partial_sweep_is_a_loud_disagreement(tmp_path, status):
    """Exit 0 or 1 claims every host was reached. The output says one was not."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, audit_reached="4/5", rc={"audit": status})
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Fleet drift audit check exited %d but reached only 4 of 5" % status in out["reason"]

    _lay(work, drift=CLEAN_DRIFT.replace("5/5", "4/5"), rc={"restart": status})
    out = _run(work, state)
    assert "Restart-drift check exited %d but reached only 4 of 5" % status in out["reason"]


def test_a_partial_audit_names_its_coverage(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, audit_reached="4/5")
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Fleet drift audit could not reach every host (4/5 reached)" in out["reason"]


def test_a_partial_distribute_sweep_is_news_every_run(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    partial = CLEAN_DISTRIBUTE.replace("targets reached: 24/24", "targets reached: 19/24")
    for _ in range(2):
        _lay(work, distribute=partial)
        out = _run(work, state)
        assert out["needs_triage"] == "true"
        assert "Distribute-drift check could not reach every target (19/24 reached)" in out["reason"]


RULED_ONLY = _key(1, 1, 1, LISTIP_LINE)
# The 2026-08-19 shape with the ruled path beside it, as the check prints it:
# discord.ini gone from every instance, so a REQUIRED path was never compared.
REQUIRED_NOT_COMPARED = (
    "KEYDRIFT: addons/ktpamx/configs/discord.ini key=<whole file> "
    "kind=file-missing-instance shape=uniform instances=24\n"
    "CHECK DID NOT RUN: required path(s) not compared: "
    "addons/ktpamx/configs/discord.ini. This is not a clean result.\n"
    + RULED_ONLY)


def test_exit_3_with_the_ruled_path_is_the_one_quiet_could_not_look(tmp_path):
    """Positive control for the three negatives below."""
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(3):
        _lay(work, config_key=RULED_ONLY, rc={"config_key": 3})
        out = _run(work, state)
        assert out == {"needs_triage": "false", "reason": "Nothing new."}, out


@pytest.mark.parametrize("status", [2, 139, 4, 127])
def test_the_ruled_path_does_not_quiet_any_other_status(tmp_path, status):
    """The ruled path is in the output every week. Only the status tells the
    standing case from a check that could not look at something else."""
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(3):
        _lay(work, config_key=RULED_ONLY, rc={"config_key": status})
        out = _run(work, state)
        assert out["needs_triage"] == "true", out
        assert "Config-key-drift check could not look (exit %d)" % status in out["reason"]


@pytest.mark.parametrize("status", [2, 139])
def test_a_required_path_not_compared_fires_every_run_beside_the_ruled_path(tmp_path, status):
    """THE REGRESSION. Missing discord.ini is one transition and then standing
    text; with the ruled path present it went quiet from the second run on."""
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(3):
        _lay(work, config_key=REQUIRED_NOT_COMPARED, rc={"config_key": status})
        out = _run(work, state)
        assert out["needs_triage"] == "true", out
        assert "Config-key-drift check could not look (exit %d)" % status in out["reason"]


def test_exit_3_does_not_quiet_output_that_contradicts_it(tmp_path):
    """Belt and braces on the quiet case: 3 claims ruled paths only."""
    work, state = tmp_path / "w", tmp_path / "s"
    unreachable = "KEYDRIFT-UNREACHABLE: KTP - Chicago 1 (TimeoutError)\n" + RULED_ONLY
    for text in (unreachable, REQUIRED_NOT_COMPARED):
        for _ in range(2):
            _lay(work, config_key=text, rc={"config_key": 3})
            out = _run(work, state)
            assert out["needs_triage"] == "true", out
            assert "Config-key-drift check could not look (exit 3)" in out["reason"]


def test_exit_3_without_a_ruled_path_fires(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(2):
        _lay(work, rc={"config_key": 3})
        out = _run(work, state)
        assert "Config-key-drift check could not look (exit 3)" in out["reason"]


def test_a_non_verdict_with_full_coverage_is_not_worded_as_a_missed_host(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, rc={"audit": 2, "restart": 2, "distribute": 3})
    reason = _run(work, state)["reason"]
    assert "Fleet drift audit exited 2 after reaching 5/5 host" in reason
    assert "Restart-drift check exited 2 after reaching 5/5 host" in reason
    assert "Distribute-drift check exited 3 after reaching 24/24 target" in reason
    assert "could not reach every" not in reason


def test_a_changed_finding_does_not_stand_in_for_the_could_not_look_reason(tmp_path):
    """A transition reason is gone next week; the could-not-look must be named now."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work)
    _run(work, state)
    _lay(work, config_key=STANDING_CONFIG_KEY.replace("nothing-to-compare: 4",
                                                     "nothing-to-compare: 4  excluded-everywhere: 0"),
         rc={"config_key": 2})
    out = _run(work, state)
    assert "Config key drift changed since last run" in out["reason"]
    assert "Config-key-drift check could not look (exit 2)" in out["reason"]


# ------------------------------------------- leg 13: static page drift, a level

def test_matching_static_pages_are_quiet(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work)
    assert _run(work, state)["needs_triage"] == "false"


def test_a_drifted_static_page_is_news_every_run(tmp_path):
    """A level: one copy to the box retires it, and until then it nags."""
    work, state = tmp_path / "w", tmp_path / "s"
    for _ in range(2):
        _lay(work, static=DRIFTED_STATIC)
        out = _run(work, state)
        assert out["needs_triage"] == "true", out
        assert "1 static page(s) differ from their tracked copy." in out["reason"]
        assert "could not" not in out["reason"]


def test_an_unfetched_static_page_is_could_not_look_not_drift(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, static=BLIND_STATIC)
    out = _run(work, state)
    assert out["needs_triage"] == "true", out
    assert "Static-page check could not reach every page (1/2 reached)." in out["reason"]
    assert "differ from their tracked copy" not in out["reason"]


def test_a_missing_static_page_report_is_news_not_silence(tmp_path):
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, static=None, rc={"static": None})
    out = _run(work, state)
    assert out["needs_triage"] == "true"
    assert "Static-page check did not complete" in out["reason"]


def test_a_repo_side_regression_in_the_restart_generator_is_news(tmp_path):
    """restart-drift exits 1 every week, so its exit code cannot carry a REPO: line."""
    work, state = tmp_path / "w", tmp_path / "s"
    _lay(work, drift=KNOWN_DRIFT)
    _run(work, state)
    _lay(work, drift="REPO: provision/install-linuxgsm.sh fails: no set -e\n" + KNOWN_DRIFT)
    out = _run(work, state)
    assert out["needs_triage"] == "true", out
    assert "changed since last run" in out["reason"]
