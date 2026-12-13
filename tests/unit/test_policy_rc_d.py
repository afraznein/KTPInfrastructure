"""The data server's policy-rc.d defers exactly the units the needrestart drop-in defers.

needrestart's override does not reach a package's own maintainer scripts: the
mysql-server upgrade on 2026-12-08 restarted MySQL through invoke-rc.d. This
file is what invoke-rc.d and deb-systemd-invoke ask first.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
POLICY = REPO / "ops" / "data-server" / "policy-rc.d" / "policy-rc.d"
DROPIN = REPO / "ops" / "data-server" / "needrestart" / "conf.d" / "50-ktp-no-auto-restart.conf"

pytestmark = pytest.mark.skipif(shutil.which("perl") is None, reason="perl not installed")


def ask(*args: str, conf: Path = DROPIN, **env: str) -> int:
    e = {k: v for k, v in os.environ.items() if k != "KTP_ALLOW_SERVICE_RESTART"}
    e["KTP_NO_AUTO_RESTART_CONF"] = str(conf)
    e.update(env)
    return subprocess.run(["perl", str(POLICY), *args], env=e, capture_output=True).returncode


def test_file_is_lf_only() -> None:
    assert b"\r" not in POLICY.read_bytes()


@pytest.mark.parametrize("unit", ["mysql", "mysql.service", "nginx", "hltv@27020.service",
                                  "hud-observer-web.service", "lan-web",
                                  "actions.runner.afraznein-KTPInfrastructure.ktp-ci-neindataatl.service"])
@pytest.mark.parametrize("action", ["start", "stop", "restart", "try-restart", "force-reload", "upgrade"])
def test_pinned_units_are_deferred(unit: str, action: str) -> None:
    assert ask(unit, action) == 101


@pytest.mark.parametrize("action", ["status", "reload", "rotate"])
def test_actions_that_keep_the_process_are_allowed(action: str) -> None:
    # A denied `status` makes invoke-rc.d answer "unknown"; nginx's logrotate uses `rotate`.
    assert ask("mysql", action) == 0
    assert ask("nginx", action) == 0


@pytest.mark.parametrize("unit", ["ssh", "cron.service", "mysqld", "nginx-debug", "vsftpd", "dbus"])
def test_other_units_are_allowed(unit: str) -> None:
    assert ask(unit, "restart") == 0


def test_invoke_rc_d_call_shapes() -> None:
    # invoke-rc.d passes --quiet and wraps a retried action in parentheses.
    assert ask("--quiet", "mysql", "(restart)") == 101
    assert ask("mysql", "restart start") == 101
    assert ask("--list", "mysql", "2") == 0
    assert ask() == 0


def test_override_lets_a_supervised_upgrade_restart() -> None:
    assert ask("mysql", "restart", KTP_ALLOW_SERVICE_RESTART="1") == 0
    assert ask("mysql", "restart", KTP_ALLOW_SERVICE_RESTART="0") == 101


def test_missing_or_broken_list_fails_open(tmp_path: Path) -> None:
    assert ask("mysql", "restart", conf=tmp_path / "absent.conf") == 0
    bad = tmp_path / "bad.conf"
    bad.write_text("this is not perl {{{\n", encoding="utf-8")
    assert ask("mysql", "restart", conf=bad) == 0


def test_an_entry_set_to_restart_is_not_deferred(tmp_path: Path) -> None:
    conf = tmp_path / "c.conf"
    conf.write_text("$nrconf{override_rc}->{qr(^mysql\\.service$)} = 1;\n", encoding="utf-8")
    assert ask("mysql", "restart", conf=conf) == 0


@pytest.mark.parametrize("unit", ["mysql", "nginx"])
def test_stop_stays_deferred_wherever_restart_is(unit: str) -> None:
    # mysql-server's preinst and postinst both stop MySQL, and only the postinst's
    # final restart starts it again: allowing stop alone leaves it down after an upgrade.
    assert ask(unit, "restart") == 101
    assert ask(unit, "stop") == 101
    assert ask(unit, "(stop)") == 101
