"""ktp-pending-restarts: says what waits for a restart, once per change, and never invents one."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ktp-pending-restarts.py"
DROPIN = REPO / "ops" / "data-server" / "needrestart" / "conf.d" / "50-ktp-no-auto-restart.conf"
HOLD = REPO / "ops" / "data-server" / "apt" / "apt.conf.d" / "52ktp-unattended-mysql-blacklist"

BATCH = """NEEDRESTART-VER: 3.6
NEEDRESTART-KCUR: 6.8.0-155-generic
NEEDRESTART-KEXP: 6.8.0-160-generic
NEEDRESTART-KSTA: 3
NEEDRESTART-SVC: mysql.service
NEEDRESTART-SVC: hud-observer.service
NEEDRESTART-SVC: dbus.service
NEEDRESTART-SVC: hltv@27020.service
"""
CLEAN = """NEEDRESTART-VER: 3.6
NEEDRESTART-KCUR: 6.8.0-155-generic
NEEDRESTART-KEXP: 6.8.0-155-generic
NEEDRESTART-KSTA: 1
"""
DAY = 86400.0


@pytest.fixture(scope="module")
def mod():
    sys.path.insert(0, str(SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("ktp_pending_restarts", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def facts(mod, text, reboot=False, pkgs=()):
    pats = mod.pinned_patterns(DROPIN.read_text(encoding="utf-8"))
    return mod.findings(mod.parse_batch(text), pats, reboot, list(pkgs))


def test_reads_every_pattern_in_the_shipped_dropin(mod) -> None:
    code = [l for l in DROPIN.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    assert len(mod.pinned_patterns(DROPIN.read_text(encoding="utf-8"))) == len(code)


def test_splits_deferred_ktp_units_from_ubuntu_defaults(mod) -> None:
    f = facts(mod, BATCH)
    assert f["deferred"] == ["hltv@27020.service", "hud-observer.service", "mysql.service"]
    assert f["other"] == ["dbus.service"]
    assert f["kernel"] == "running 6.8.0-155-generic, installed 6.8.0-160-generic"


def test_clean_box_is_not_pending(mod) -> None:
    assert not mod.is_pending(facts(mod, CLEAN))
    assert mod.fingerprint(facts(mod, CLEAN)) == ""


def test_ubuntu_defaults_alone_do_not_post(mod) -> None:
    f = facts(mod, CLEAN + "NEEDRESTART-SVC: dbus.service\n")
    assert f["other"] == ["dbus.service"] and not mod.is_pending(f)


@pytest.mark.parametrize("ksta,pending", [(0, False), (1, False), (2, True), (3, True)])
def test_kernel_status(mod, ksta, pending) -> None:
    f = facts(mod, CLEAN.replace("KSTA: 1", f"KSTA: {ksta}"))
    assert mod.is_pending(f) is pending


def test_reboot_flag_and_microcode_are_pending(mod) -> None:
    assert mod.is_pending(facts(mod, CLEAN, reboot=True, pkgs=["libc6", "libc6"]))
    assert facts(mod, CLEAN, reboot=True, pkgs=["libc6", "libc6"])["reboot_pkgs"] == ["libc6"]
    assert mod.is_pending(facts(mod, CLEAN + "NEEDRESTART-UCSTA: 2\n"))


def test_posts_on_change_reminds_weekly_and_clears_once(mod) -> None:
    S = mod.routing.Severity
    f = facts(mod, BATCH)
    fp = mod.fingerprint(f)
    assert mod.decide(f, {}, 1000.0) is S.WARN
    assert mod.decide(f, {"fingerprint": fp, "posted_at": 1000.0}, 1000.0 + DAY) is None
    assert mod.decide(f, {"fingerprint": fp, "posted_at": 1000.0}, 1000.0 + 7 * DAY) is S.WARN
    # A different set is news even a minute later.
    g = facts(mod, BATCH.replace("NEEDRESTART-SVC: mysql.service\n", ""))
    assert mod.decide(g, {"fingerprint": fp, "posted_at": 1000.0}, 1060.0) is S.WARN
    clean = facts(mod, CLEAN)
    assert mod.decide(clean, {"fingerprint": fp, "posted_at": 1000.0}, 2000.0) is S.RECOVERY
    assert mod.decide(clean, {"fingerprint": "", "posted_at": 2000.0}, 3000.0) is None
    assert mod.decide(clean, {}, 3000.0) is None


def test_unreadable_stamp_counts_as_never_posted(mod) -> None:
    f = facts(mod, BATCH)
    fp = mod.fingerprint(f)
    assert mod.decide(f, {"fingerprint": fp, "posted_at": "junk"}, 8 * DAY) is mod.routing.Severity.WARN
    assert mod.decide(f, {"fingerprint": fp, "posted_at": None}, 8 * DAY) is mod.routing.Severity.WARN


def test_embed_names_the_units_and_the_kernel(mod) -> None:
    e = mod.build_embed(facts(mod, BATCH), mod.routing.Severity.WARN, "neindataatl")
    assert "`mysql.service`" in e["description"] and "6.8.0-160-generic" in e["description"]
    assert e["color"] == mod.routing.COLORS[mod.routing.Severity.WARN]
    assert len(e["description"]) <= 3900


def run_main(mod, monkeypatch, tmp_path, batch, status=200, hold=None):
    posts = []
    monkeypatch.setattr(mod, "run_needrestart", lambda: batch)
    monkeypatch.setattr(mod, "REBOOT_FLAG", str(tmp_path / "reboot-required"))
    monkeypatch.setattr(mod, "post_embed", lambda *a: (posts.append(a), (status, ""))[1])
    conf = tmp_path / "relay.conf"
    conf.write_text("RELAY_URL=https://relay.invalid/x\nAUTH_SECRET=s\n"
                    "KTP_CHANNEL_OPS_DAILY=123456789012345678\n", encoding="utf-8")
    monkeypatch.delenv("KTP_CHANNEL_OPS_DAILY", raising=False)
    state = tmp_path / "state.json"
    rc = mod.main(["--pin-conf", str(DROPIN), "--relay-conf", str(conf), "--state", str(state),
                   "--hold-conf", str(hold or tmp_path / "no-hold-dropin")])
    return rc, posts, state


def test_main_posts_then_stays_quiet(mod, monkeypatch, tmp_path) -> None:
    rc, posts, state = run_main(mod, monkeypatch, tmp_path, BATCH)
    assert rc == 0 and len(posts) == 1 and posts[0][2] == "123456789012345678"
    assert json.loads(state.read_text())["fingerprint"]
    rc, posts, _ = run_main(mod, monkeypatch, tmp_path, BATCH)
    assert rc == 0 and posts == []


def test_failed_post_does_not_advance_state(mod, monkeypatch, tmp_path) -> None:
    rc, posts, state = run_main(mod, monkeypatch, tmp_path, BATCH, status=502)
    assert rc == 1 and len(posts) == 1 and not state.exists()


def test_a_check_that_could_not_run_fails(mod, monkeypatch, tmp_path) -> None:
    def boom():
        raise RuntimeError("needrestart exited 1")
    monkeypatch.setattr(mod, "run_needrestart", boom)
    assert mod.main(["--pin-conf", str(DROPIN), "--state", str(tmp_path / "s.json")]) == 2


# Measured on the data server: dpkg-query and apt-cache policy shapes, versions as installed there.
DPKG = (
    "ii \tlibdbd-mysql-perl\t4.052-1ubuntu3\n"
    "ii \tlibmysqlclient21\t8.0.46-0ubuntu0.24.04.6\n"
    "ii \tmysql-common\t5.8+1.1.0build1\n"
    "ii \tmysql-server-8.0\t8.0.46-0ubuntu0.24.04.6\n"
    "rc \tmysql-server-5.7\t5.7.42-0ubuntu0.18.04.1\n"
    "ii \tnginx\t1.24.0-2ubuntu7.5\n"
)
POLICY_NEW = """mysql-server-8.0:
  Installed: 8.0.46-0ubuntu0.24.04.6
  Candidate: 8.0.47-0ubuntu0.24.04.1
  Version table:
     8.0.47-0ubuntu0.24.04.1 500
        500 http://archive.example/ubuntu noble-updates/main amd64 Packages
        500 http://security.example/ubuntu noble-security/main amd64 Packages
 *** 8.0.46-0ubuntu0.24.04.6 500
        100 /var/lib/dpkg/status
libmysqlclient21:
  Installed: 8.0.46-0ubuntu0.24.04.6
  Candidate: 8.0.47-0ubuntu0.24.04.1
  Version table:
     8.0.47-0ubuntu0.24.04.1 500
        500 http://archive.example/ubuntu noble-updates/main amd64 Packages
 *** 8.0.46-0ubuntu0.24.04.6 500
        500 http://security.example/ubuntu noble-security/main amd64 Packages
        100 /var/lib/dpkg/status
mysql-common:
  Installed: 5.8+1.1.0build1
  Candidate: 5.8+1.1.0build1
  Version table:
 *** 5.8+1.1.0build1 500
        500 http://archive.example/ubuntu noble/main amd64 Packages
        100 /var/lib/dpkg/status
"""


def _newer(a, b):
    return a != b and a > b


def held(mod, policy=POLICY_NEW):
    pats = mod.held_patterns(HOLD.read_text(encoding="utf-8"))
    return mod.held_upgrades(mod.parse_installed(DPKG), pats, mod.parse_policy(policy), _newer)


def test_hold_reads_the_shipped_dropin(mod) -> None:
    names = [p.pattern for p in mod.held_patterns(HOLD.read_text(encoding="utf-8"))]
    assert names == ["mysql-", "libmysqlclient"]


def test_held_upgrade_names_versions_and_security_pocket(mod) -> None:
    h = held(mod)
    assert [x["package"] for x in h] == ["libmysqlclient21", "mysql-server-8.0"]
    srv = h[1]
    assert (srv["installed"], srv["candidate"]) == ("8.0.46-0ubuntu0.24.04.6", "8.0.47-0ubuntu0.24.04.1")
    assert srv["security"] is True
    # The security line under libmysqlclient21 belongs to the installed version, not the candidate.
    assert h[0]["security"] is False


def test_no_newer_candidate_is_quiet(mod) -> None:
    same = POLICY_NEW.replace("Candidate: 8.0.47-0ubuntu0.24.04.1", "Candidate: 8.0.46-0ubuntu0.24.04.6")
    assert held(mod, same) == []
    assert not mod.is_pending(mod.findings(mod.parse_batch(CLEAN), [], False, [], []))


def test_a_held_upgrade_alone_is_pending_and_posts(mod) -> None:
    f = mod.findings(mod.parse_batch(CLEAN), [], False, [], held(mod))
    assert mod.is_pending(f)
    e = mod.build_embed(f, mod.routing.Severity.WARN, "neindataatl")
    assert "held for a hand upgrade" in e["description"]
    assert "`mysql-server-8.0` 8.0.46-0ubuntu0.24.04.6 \u2192 8.0.47-0ubuntu0.24.04.1 (security)" in e["description"]
    assert "systemctl restart" not in e["description"]
    assert e["title"].endswith("upgrade held for a hand install")


def test_fingerprint_without_holds_is_unchanged(mod) -> None:
    f = facts(mod, BATCH)
    assert "held" not in json.loads(mod.fingerprint(f))
    g = mod.findings(mod.parse_batch(BATCH), mod.pinned_patterns(DROPIN.read_text(encoding="utf-8")),
                     False, [], held(mod))
    assert mod.fingerprint(g) != mod.fingerprint(f)


def test_main_posts_a_held_upgrade(mod, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(mod, "run_dpkg_query", lambda: DPKG)
    monkeypatch.setattr(mod, "run_apt_policy", lambda pkgs: POLICY_NEW)
    monkeypatch.setattr(mod, "version_newer", _newer)
    rc, posts, state = run_main(mod, monkeypatch, tmp_path, CLEAN, hold=HOLD)
    assert rc == 0 and len(posts) == 1
    assert "mysql-server-8.0" in posts[0][3]["description"]
    assert "held" in json.loads(state.read_text())["fingerprint"]


def test_main_fails_when_apt_cannot_answer(mod, monkeypatch, tmp_path) -> None:
    def boom():
        raise RuntimeError("dpkg-query exited 2")
    monkeypatch.setattr(mod, "run_dpkg_query", boom)
    rc, posts, _ = run_main(mod, monkeypatch, tmp_path, CLEAN, hold=HOLD)
    assert rc == 2 and posts == []
