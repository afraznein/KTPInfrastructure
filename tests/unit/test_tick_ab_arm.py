"""tick-ab-arm.py: one sys_ticrate arm on one instance, with every gate faked.

Nothing here opens a socket or an SSH session. The game host is a dict of files, the
MySQL login is a function returning what `mysql --batch` would print, and rcon is a
function that answers or raises. The cases that matter most are the refusals: a failed
rcon read and an open match must each stop the run before any byte is written.
"""
from __future__ import annotations

import hashlib
import importlib.util
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))


def _load():
    spec = importlib.util.spec_from_file_location("tick_ab_arm", SCRIPTS / "tick-ab-arm.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tick_ab_arm"] = mod  # dataclasses resolve string annotations through it
    spec.loader.exec_module(mod)
    return mod


t = _load()

CONTROL = b"// per-instance A/B overrides\r\nsv_unlag_estimator 0\r\n"
ARMED = CONTROL + b"sys_ticrate 667\r\n"
BASE = hashlib.md5(CONTROL).hexdigest()
DODSERVER = (b'hostname "x"\nrcon_password "not-a-real-one"\nsys_ticrate 1500\n'
             b"exec configs/ab_local.cfg\n")
CFG = "dod-27015/serverfiles/dod/configs/ab_local.cfg"
DSC = "dod-27015/serverfiles/dod/dodserver.cfg"
NOON_ET = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("America/New_York")).timestamp()

PROOF_OK = ("IDENTITY=ktp_ro@localhost\n"
            "GRANT SELECT ON `hlstatsx`.* TO `ktp_ro`@`localhost`\n"
            "ERROR 1193 (HY000) at line 1: Unknown system variable 'ktp_ro_no_such_variable'\n")


class FakeGame:
    def __init__(self, cfg=CONTROL, dodserver=DODSERVER):
        self.files = {CFG: cfg, DSC: dodserver}
        self.calls = []
        self.corrupt_write = False

    def read(self, rel):
        if rel not in self.files:
            raise FileNotFoundError(rel)
        return self.files[rel]

    def backup(self, rel, stamp, port):
        name = f"tick-ab-backups/ab_local.cfg.{port}.bak-{stamp}"
        self.files[name] = self.files[rel]
        self.calls.append(("backup", rel))
        return name, hashlib.md5(self.files[name]).hexdigest()

    def replace(self, rel, data):
        self.calls.append(("replace", rel))
        self.files[rel] = data + (b"x" if self.corrupt_write else b"")

    def restore(self, rel, backup_rel):
        self.calls.append(("restore", rel))
        self.files[rel] = self.files[backup_rel]
        return True

    @property
    def wrote(self):
        return any(c[0] == "replace" for c in self.calls)


def mysql(open_rows=(), host_rows=12, proof=PROOF_OK, empty=False):
    seen = []

    def exec_(cmd, stdin):
        seen.append(stdin)
        if stdin is None:
            return proof, "", 0
        if empty:
            return "", "", 0
        if "host_rows" in stdin:
            return f"host_rows\n{host_rows}\n", "", 0
        body = "".join(f"{r}\n" for r in open_rows)
        return "match_id\tstarted_at\tmatch_type\n" + body, "", 0

    exec_.seen = seen
    return exec_


def rcon(values=None, fail=None):
    values = values or {"sv_unlag_estimator": "0", "sys_ticrate": "1500"}

    def read(ip, port, pw, cvar):
        if fail == cvar or fail == "all":
            raise t.CouldNotLook(f"rcon read of {cvar} failed (timeout)")
        return values[cvar]
    return read


def run(game=None, arm="667", apply=True, sql=None, rc=None, now=NOON_ET, base=BASE):
    game = game or FakeGame()
    deps = t.Deps(game=game, mysql_exec=sql or mysql(), rcon=rc or rcon(), now=lambda: now)
    return t.execute("denver", 27015, arm, apply, base, deps), game


# ------------------------------------------------------------------ applying and reverting

def test_arm_667_inserts_one_crlf_line_and_backs_up_first():
    out, game = run()
    assert out.action == "written" and out.code == 0
    assert game.files[CFG] == ARMED
    assert [c[0] for c in game.calls] == ["backup", "replace"]
    assert out.facts["backup_md5"] == BASE


def test_revert_gives_back_the_control_bytes_exactly():
    out, game = run(game=FakeGame(cfg=ARMED), arm="1500")
    assert out.action == "written"
    assert hashlib.md5(game.files[CFG]).hexdigest() == BASE


def test_dry_run_is_the_default_shape_and_writes_nothing():
    out, game = run(apply=False)
    assert out.action == "dry-run-would-write" and out.code == 0
    assert not game.wrote and game.files[CFG] == CONTROL
    assert out.facts["after_md5"] == hashlib.md5(ARMED).hexdigest()


def test_already_in_the_arm_is_a_no_op():
    out, game = run(game=FakeGame(cfg=ARMED), arm="667")
    assert out.action == "already-in-arm" and not game.wrote


def test_an_lf_file_stays_lf():
    lf = CONTROL.replace(b"\r\n", b"\n")
    out, game = run(game=FakeGame(cfg=lf), base=hashlib.md5(lf).hexdigest())
    assert game.files[CFG] == lf + b"sys_ticrate 667\n"


def test_a_mismatched_write_is_rolled_back_and_not_reported_as_done():
    game = FakeGame()
    game.corrupt_write = True
    with pytest.raises(t.CouldNotLook, match="backup restored"):
        run(game=game)
    assert game.files[CFG] == CONTROL


# ------------------------------------------------------------------ refusals before any write

def test_a_failed_rcon_read_refuses_and_is_never_read_as_zero():
    game = FakeGame()
    with pytest.raises(t.CouldNotLook, match="sv_unlag_estimator"):
        run(game=game, rc=rcon(fail="sv_unlag_estimator"))
    assert not game.wrote


def test_a_failed_ticrate_read_refuses_too():
    game = FakeGame()
    with pytest.raises(t.CouldNotLook):
        run(game=game, rc=rcon(fail="sys_ticrate"))
    assert not game.wrote


def test_a_live_match_refuses():
    game = FakeGame()
    with pytest.raises(t.Refused, match="open match"):
        run(game=game, sql=mysql(open_rows=["m123\t2026-12-16 16:40:00\t2man"]))
    assert not game.wrote


def test_a_live_match_refuses_a_revert_as_well():
    game = FakeGame(cfg=ARMED)
    with pytest.raises(t.Refused, match="open match"):
        run(game=game, arm="1500", sql=mysql(open_rows=["m1\t2026-12-16 16:40:00\t12man"]))
    assert not game.wrote


# NOON_ET is 17:00 UTC on 2026-12-16, so the 8 h cutoff is 09:00:00 UTC that day.

def test_a_may_orphan_no_longer_refuses():
    game = FakeGame()
    out, game = run(game=game, apply=False, sql=mysql(open_rows=[
        "1778463314-DEN1\t2026-05-11 01:35:14\tscrim",
        "1779844863-DEN1\t2026-05-27 01:21:03\tscrim"]))
    assert out.action == "dry-run-would-write"
    assert out.facts["open_matches"] == 0 and out.facts["stale_open_matches"] == 2
    assert not game.wrote


def test_a_match_opened_an_hour_ago_still_refuses_beside_orphans():
    game = FakeGame()
    with pytest.raises(t.Refused, match="1 open match row"):
        run(game=game, sql=mysql(open_rows=["old\t2026-05-11 01:35:14\tscrim",
                                            "m1\t2026-12-16 16:00:00\tscrim"]))
    assert not game.wrote


@pytest.mark.parametrize("started,refuses", [
    ("2026-12-16 09:00:01", True),    # one second inside the bound
    ("2026-12-16 09:00:00", False),   # exactly 8 h: /api/match/current filters started_at > cutoff
    ("2026-12-16 08:59:59", False),
])
def test_the_cutoff_matches_the_ac_api_bound(started, refuses):
    game = FakeGame()
    sql = mysql(open_rows=[f"m\t{started}\tscrim"])
    if refuses:
        with pytest.raises(t.Refused, match="open match"):
            run(game=game, sql=sql)
    else:
        out, _ = run(game=game, apply=False, sql=sql)
        assert out.facts["stale_open_matches"] == 1
    assert not game.wrote


def test_an_unparseable_start_time_refuses():
    with pytest.raises(t.Refused, match="open match"):
        run(sql=mysql(open_rows=["m\tNULL\tscrim"]))


def test_the_bound_is_the_ac_api_constant():
    assert t.OPEN_MATCH_MAX_AGE_HOURS == 8


def test_an_empty_mysql_answer_is_not_no_match():
    game = FakeGame()
    with pytest.raises(t.CouldNotLook, match="not reading that as no match"):
        run(game=game, sql=mysql(empty=True))
    assert not game.wrote


def test_a_failed_read_only_proof_refuses():
    with pytest.raises(t.CouldNotLook, match="read-only proof"):
        run(sql=mysql(proof="IDENTITY=root@localhost\n"))


def test_an_endpoint_never_recorded_cannot_prove_the_gate():
    with pytest.raises(t.CouldNotLook, match="unproven"):
        run(sql=mysql(host_rows=0))


def test_the_match_query_is_bounded_and_on_the_endpoint():
    sql = mysql()
    run(sql=sql)
    q = [s for s in sql.seen if s and "ended_at IS NULL" in s][0]
    assert q.startswith("SET SESSION max_execution_time=10000;")
    assert "server_endpoint = '66.163.114.109:27015'" in q


def test_a_live_estimator_not_zero_refuses():
    game = FakeGame()
    with pytest.raises(t.Refused, match="estimator"):
        run(game=game, rc=rcon({"sv_unlag_estimator": "1", "sys_ticrate": "1500"}))
    assert not game.wrote


def test_a_file_estimator_not_zero_refuses():
    game = FakeGame(cfg=CONTROL.replace(b"estimator 0", b"estimator 1"))
    with pytest.raises(t.Refused, match="estimator"):
        run(game=game, base=hashlib.md5(game.files[CFG]).hexdigest())
    assert not game.wrote


def test_a_control_that_drifted_from_the_pin_refuses():
    with pytest.raises(t.Refused, match="pinned"):
        run(base="0" * 32)


def test_mixed_line_ends_refuse():
    with pytest.raises(t.Refused, match="mixes"):
        run(game=FakeGame(cfg=b"// a\r\nsv_unlag_estimator 0\n"))


def test_a_third_ticrate_value_refuses():
    with pytest.raises(t.Refused, match="neither arm"):
        run(game=FakeGame(cfg=CONTROL + b"sys_ticrate 1000\r\n"))


def test_dodserver_overriding_after_the_exec_refuses():
    bad = b'rcon_password "p"\nexec configs/ab_local.cfg\nsys_ticrate 1500\n'
    with pytest.raises(t.Refused, match="AFTER"):
        run(game=FakeGame(dodserver=bad))


def test_the_nightly_window_refuses():
    late = datetime(2026, 12, 16, 2, 50, tzinfo=ZoneInfo("America/New_York")).timestamp()
    game = FakeGame()
    with pytest.raises(t.Refused, match="02:45"):
        run(game=game, now=late)
    assert not game.wrote


# ------------------------------------------------------------------ the pieces

def test_challenge_parse_survives_the_trailing_nul():
    assert t.parse_challenge(b"\xff\xff\xff\xffchallenge rcon 123456789\n\x00") == "123456789"


def test_an_unanswered_cvar_is_not_a_value():
    with pytest.raises(t.CouldNotLook):
        t.parse_cvar(b"\xff\xff\xff\xfflBad rcon_password.\n\x00", "sv_unlag_estimator")
    assert t.parse_cvar(b'\xff\xff\xff\xffl"sys_ticrate" is "1500"\n\x00', "sys_ticrate") == "1500"


def test_rcon_never_sends_anything_but_a_read():
    with pytest.raises(ValueError):
        t.rcon_read("192.0.2.1", 27015, "p", "sys_ticrate 667")


def test_the_insertion_proof_rejects_a_second_change():
    with pytest.raises(t.Refused):
        t.prove_single_line_insertion(CONTROL, ARMED.replace(b"overrides", b"overridez"), b"\r\n")


def test_the_proof_fixture_passes_the_real_proof_parser():
    assert t.ktp_mysql_ro.proof_problems(PROOF_OK) == []


def test_main_prints_a_ledger_line_and_exits_1_on_refusal(monkeypatch, capsys):
    game = FakeGame()
    game.close = lambda: None
    monkeypatch.setattr(t, "_connect_game", lambda host: game)
    monkeypatch.setattr(t.ktp_mysql_ro, "_ssh_exec_factory",
                        lambda: mysql(open_rows=["m9\t2026-12-16 16:00:00\tscrim"]))
    monkeypatch.setattr(t, "rcon_read", rcon())
    monkeypatch.setattr(t.time, "time", lambda: NOON_ET)
    code = t.main(["--host", "denver", "--port", "27015", "--arm", "667", "--apply",
                   "--base-md5", BASE])
    out = capsys.readouterr()
    assert code == 1
    assert "LEDGER tick-ab" in out.out and "action=refused" in out.out
    assert "denver:27015 (66.163.114.109:27015) arm=667" in out.out
    assert "live_sv_unlag_estimator=0" in out.out and "before_md5=" + BASE in out.out
    assert "not-a-real-one" not in out.out + out.err
    assert not game.wrote

