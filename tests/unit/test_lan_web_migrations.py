"""ktp-lan-web-migrations: what the deploy gate is told about the box's schema.

The dangerous answer is a clean one that was never measured, so every path
that did not read a real applied list must exit 2, never 0."""
from __future__ import annotations

import importlib.util
import os
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO_ROOT, "scripts", "ktp-lan-web-migrations.py")
DEPLOY = os.path.join(REPO_ROOT, "provision", "deploy-lan-web.sh")


def _load():
    spec = importlib.util.spec_from_file_location("ktp_lan_web_migrations", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ktp_lan_web_migrations"] = mod
    spec.loader.exec_module(mod)
    return mod


mig = _load()


def _answer(*names):
    return "\n".join([mig.BEGIN, *(mig.ROW + n for n in names), mig.END]) + "\n"


def test_the_markers_bound_the_answer():
    noise = "Running as unit: run-u1.service\n" + _answer("0001_init.sql", "0002_settings.sql")
    assert mig.parse_applied(noise) == ["0001_init.sql", "0002_settings.sql"]


@pytest.mark.parametrize("stdout", ["", "APPLIED 0001_init.sql\n",
                                    "LAN_MIGRATIONS_BEGIN\nAPPLIED 0001_init.sql\n"])
def test_a_truncated_answer_is_not_an_answer(stdout):
    assert mig.parse_applied(stdout) is None


def test_crlf_does_not_leak_into_the_names():
    assert mig.parse_applied(_answer("0001_init.sql").replace("\n", "\r\n")) == ["0001_init.sql"]


def test_pending_is_release_minus_applied_in_order():
    release = ["0001_a.sql", "0002_b.sql", "0003_c.sql"]
    assert mig.pending(release, ["0001_a.sql", "0003_c.sql"]) == ["0002_b.sql"]
    assert mig.pending(release, release) == []


def test_report_exits_1_and_names_each_pending_file(capsys):
    assert mig.report(["0001_a.sql", "0002_b.sql"], ["0001_a.sql"]) == mig.EXIT_PENDING
    out = capsys.readouterr().out
    assert "PENDING (1)" in out and "0002_b.sql" in out and "newest 0001_a.sql" in out


def test_report_exits_0_when_everything_is_recorded(capsys):
    assert mig.report(["0001_a.sql"], ["0001_a.sql"]) == mig.EXIT_CLEAN
    assert "no pending migrations" in capsys.readouterr().out


def test_a_box_ahead_of_the_checkout_is_shown_but_not_pending(capsys):
    assert mig.report(["0001_a.sql"], ["0001_a.sql", "0002_b.sql"]) == mig.EXIT_CLEAN
    assert "? 0002_b.sql" in capsys.readouterr().out


def test_the_release_list_is_the_real_migrations_directory():
    names = mig.release_migrations(mig.MIG_DIR)
    assert names and names == sorted(names) and all(n.endswith(".sql") for n in names)
    assert "0001_init.sql" in names


def test_an_empty_applied_list_is_could_not_look(monkeypatch, capsys):
    monkeypatch.setattr(mig, "fetch_applied", lambda: [])
    assert mig.main() == mig.EXIT_FAILED


def test_a_failed_remote_query_is_could_not_look(monkeypatch):
    def boom():
        raise RuntimeError("remote query exited 1")
    monkeypatch.setattr(mig, "fetch_applied", boom)
    assert mig.main() == mig.EXIT_FAILED


def test_main_reports_pending_from_a_real_answer(monkeypatch):
    names = mig.release_migrations(mig.MIG_DIR)
    monkeypatch.setattr(mig, "fetch_applied", lambda: names[:-1])
    assert mig.main() == mig.EXIT_PENDING
    monkeypatch.setattr(mig, "fetch_applied", lambda: names)
    assert mig.main() == mig.EXIT_CLEAN


def test_the_remote_command_runs_as_the_service_under_its_env_file():
    cmd = mig.remote_command()
    assert cmd.startswith("systemd-run ") and "--wait" in cmd and "--pipe" in cmd
    assert "EnvironmentFile=/etc/ktp/lan-web.env" in cmd and "User=lanweb" in cmd
    assert "lan_schema_migrations" in cmd


def test_the_remote_snippet_compiles():
    compile(mig.REMOTE_PY, "<remote>", "exec")


# -- the deploy script wires it in ------------------------------------------
def _deploy():
    with open(DEPLOY, encoding="utf-8") as fh:
        return fh.read()


def test_deploy_runs_the_migration_check_and_has_an_override():
    src = _deploy()
    assert "ktp-lan-web-migrations.py" in src
    assert "--allow-pending-migrations)" in src


def test_deploy_refuses_on_pending_and_on_could_not_look_before_any_rsync():
    src = _deploy()
    gate = src.index("== pre-flight: migrations ==")
    assert gate < src.index("== backup") < src.index("== deploy ==")
    assert "MIG_RC" in src and "refusing to deploy" in src.lower()
