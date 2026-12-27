"""`--dry-run` reads and never writes, and Ctrl-C never leaves an unrecorded wave.

The dry run said it made no connection while it read the whole fleet, closed a
finished wave in the ledger and saved plugins and modules to a temp directory. A
Ctrl-C after the last upload said the wave was being taken back while it stayed
staged, and one during the permission or manifest pass skipped the ledger.

Runs against `fake_fleet.FakeFleet`; nothing touches a host.
"""

from __future__ import annotations

import hashlib
import tempfile

import pytest

from tests.unit.stage_harness import (MODULE, MODULES, PLUGIN, PLUGINS,  # noqa: F401
                                      TUESDAY_EVENING, harness, load)

sw = load("stage_wave_dry_run", "stage-wave.py")

OLD = "a" * 32
ROWS = f"| Component | Live | Since | Hash |\n|---|---|---|---|\n| KTPCvarChecker | 1 | x | `{OLD}` |\n"


def _due_wave(h, tmp_path, monkeypatch):
    """An activated wave whose row already agrees: the gate's cue to close it."""
    rows = tmp_path / "rows.md"
    rows.write_text(ROWS, encoding="utf-8")
    monkeypatch.setenv("KTP_CLAUDE_MD", str(rows))
    sw.ledger.record_wave([{"basename": "ktp_cvar.amxx", "md5": OLD, "remote_dir": PLUGINS}],
                          hosts=["denver"], targets=5, staged_at=TUESDAY_EVENING - 2 * 86400)


def _args(h, *extra):
    return ["--hosts", "denver", "-f", str(h.module), "--expect", f"{MODULE}={h.md5}",
            "--allow-missing-base", *extra]


def _snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_dry_run_writes_nothing_anywhere(harness, tmp_path, monkeypatch, capsys):
    _due_wave(harness, tmp_path, monkeypatch)
    temp = []
    for name in ("mkstemp", "mkdtemp"):
        real = getattr(tempfile, name)
        monkeypatch.setattr(tempfile, name,
                            lambda *a, _r=real, **k: temp.append(a) or _r(*a, **k))
    before = _snapshot(tmp_path)
    code = harness.main(*_args(harness, "--dry-run", "--pull-live", str(tmp_path / "rollback")))
    out = capsys.readouterr().out
    assert code == 0, out
    assert _snapshot(tmp_path) == before
    assert temp == []
    assert not (tmp_path / "rollback").exists()
    assert "no connection" not in out and "nothing staged and nothing written" in out
    # It did look: the module gate reported on every target.
    assert "every live plugin's natives survive on 5 instance(s)" in out


def test_a_real_stage_still_closes_the_finished_wave(harness, tmp_path, monkeypatch):
    """Control: the ledger write the dry run skips is one a real run makes."""
    _due_wave(harness, tmp_path, monkeypatch)
    assert harness.main(*_args(harness)) == 0
    closed = [w for w in harness.waves() if w.get("reconciled_at")]
    assert [w["artifacts"][0]["basename"] for w in closed] == ["ktp_cvar.amxx"]


def test_a_remote_plugin_and_module_are_read_without_a_local_file(harness, monkeypatch):
    ng = sw.natgate
    monkeypatch.setattr(ng.tempfile, "mkstemp", lambda *a, **k: pytest.fail("wrote a temp file"))
    so = ng._synth_so(["alpha_native"])
    harness.fleet.write("denver", 27015, f"{MODULES}/{MODULE}", so)
    client = sw.paramiko.SSHClient()
    client.connect(sw.d2f.SERVERS["denver"]["host"])
    sftp = client.open_sftp()
    home = "/home/dodserver"
    assert ng._fetch_natives(sftp, home, "dod-27015", PLUGIN) == {"register_plugin", "get_user_name"}
    assert ng._fetch_natives(sftp, home, "dod-27015", "absent.amxx") is None
    listing = f"{hashlib.md5(so).hexdigest()}  ./modules/{MODULE}\nKTPNG_SOLIST_DONE\n"
    names, why = ng.instance_registered_natives(lambda _c: listing, sftp, home, "dod-27015", {})
    assert (names, why) == ({"alpha_native"}, None)


def _interrupt_after_every_upload(monkeypatch):
    real, hit = sw.as_completed, []

    def once(futs):
        futs = list(futs)
        if not hit:
            hit.append(1)
            for f in futs:
                f.result()
            raise KeyboardInterrupt
        return real(futs)
    monkeypatch.setattr(sw, "as_completed", once)


def test_an_interrupt_after_the_last_upload_says_the_wave_stays(harness, monkeypatch, capsys):
    _interrupt_after_every_upload(monkeypatch)
    assert harness.main("--hosts", "denver", *harness.stage_args()) == 0
    err = capsys.readouterr().err
    assert "too late" in err and "stays staged" in err
    assert "taking back" not in err
    assert len(harness.staged()) == 5
    assert len(harness.waves()) == 1


@pytest.mark.parametrize("step", ["mode_match", "write_manifests"])
def test_an_interrupt_after_the_stage_still_leaves_a_recorded_wave(harness, monkeypatch, step):
    def boom(*_a, **_k):
        raise KeyboardInterrupt
    monkeypatch.setattr(sw, step, boom)
    try:
        code = harness.main("--hosts", "denver", *harness.stage_args())
    except KeyboardInterrupt:
        code = "raw KeyboardInterrupt"
    assert len(harness.staged()) == 5
    (wave,) = harness.waves()
    assert wave["artifacts"][0]["md5"] == harness.md5
    assert "INTERRUPTED after the stage" in str(code)


def test_an_interrupt_while_recording_prints_the_hand_record_line(harness, monkeypatch, capsys):
    def boom(*_a, **_k):
        raise KeyboardInterrupt
    monkeypatch.setattr(sw.ledger, "record_wave", boom)
    try:
        harness.main("--hosts", "denver", *harness.stage_args())
    except KeyboardInterrupt:
        pass
    assert "ktp-wave-ledger.py record -a" in capsys.readouterr().err


def test_the_runner_hint_names_the_plugins_the_runner_holds(harness, tmp_path, capsys):
    plugin = tmp_path / "local" / PLUGIN
    plugin.write_bytes(harness.plugin)
    assert harness.main("--hosts", "denver", "-f", str(plugin), "--allow-missing-base",
                        "--allow-unreconciled", "--allow-unresolved-natives") == 0
    out = capsys.readouterr().out
    hint = out[out.index("KTP_TEST_MODE runner build"):]
    for name in sw.RUNNER_TESTMODE_PLUGINS:
        assert name.removesuffix(".amxx") in hint
    assert "KTPHudObserver" not in hint
