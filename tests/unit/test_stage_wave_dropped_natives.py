"""stage-wave.py refuses a module that drops a native a LIVE plugin calls.

The native-resolution gate reads the plugin side of a wave and used to return
early when the wave held no `.amxx`, so a dodx/reapi/curl/core build that dropped
or renamed a native staged cleanly and every plugin calling it went ps_bad_load
at 03:00. This gate reads every target's live plugins and modules instead.

Runs against `fake_fleet.FakeFleet`; nothing touches a host.
"""

from __future__ import annotations

from tests.unit.stage_harness import (MODULE, MODULES, PLUGIN, PLUGIN_NATIVES,  # noqa: F401
                                      PLUGINS, harness, load, md5)

sw = load("stage_wave_dropped_natives", "stage-wave.py")
d2f = sw.d2f

USED = "dodx_get_shot_target3"
UNUSED = "dodx_old_unused_native"
CALLER = "ktp_caller.amxx"


def _so(*names):
    return b"\x7fELF\x00" + b"\x00".join(n.encode() for n in names) + b"\x00"


def _set_incoming(h, *names):
    h.module.write_bytes(_so(*names))
    h.md5 = md5(h.module.read_bytes())


def _set_live(h, *names, where=None):
    for hk, info in d2f.SERVERS.items():
        for p in info["ports"]:
            if where is None or (hk, p) in where:
                h.fleet.write(hk, p, f"{MODULES}/{MODULE}", _so(*names))


def _add_caller(h, hk, port):
    h.fleet.write(hk, port, f"{PLUGINS}/{CALLER}", sw.natgate._synth_amxx(["register_plugin", USED]))


def _refused(code):
    return "Aborting (nothing staged)" in str(code)


def test_a_module_that_drops_a_called_native_refuses(harness, capsys):
    _set_live(harness, "dodx_base", USED)
    _set_incoming(harness, "dodx_base")
    _add_caller(harness, "denver", 27017)
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert _refused(code) and "--allow-dropped-natives" in str(code)
    err = capsys.readouterr().err
    assert f"[denver:27017] {CALLER}: {USED} (was in {MODULE})" in err
    # Only the instance that runs the caller is named.
    assert "[denver:27015]" not in err
    assert harness.staged() == [] and harness.fleet.puts == []
    assert harness.waves() == []


def test_a_module_that_only_adds_natives_stages(harness):
    _set_live(harness, "dodx_base", USED)
    _set_incoming(harness, "dodx_base", USED, "dodx_brand_new_native")
    _add_caller(harness, "denver", 27017)
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert code in (0, None)
    assert len(harness.staged()) == 5
    (wave,) = harness.waves()
    assert wave["dropped_natives"] is None


def test_removing_a_native_no_plugin_calls_stages(harness):
    _set_live(harness, "dodx_base", USED, UNUSED)
    _set_incoming(harness, "dodx_base", USED)
    _add_caller(harness, "denver", 27017)
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert code in (0, None)
    assert len(harness.staged()) == 5


def test_a_native_another_module_still_exports_is_not_dropped(harness):
    _set_live(harness, "dodx_base", USED)
    _set_incoming(harness, "dodx_base")
    for p in range(27015, 27020):
        harness.fleet.write("denver", p, f"{MODULES}/reapi_ktp_i386.so", _so("reapi_x", USED))
    _add_caller(harness, "denver", 27017)
    code = harness.main("--hosts", "denver", *harness.stage_args())
    assert code in (0, None)


def test_the_override_needs_a_reason_and_records_it(harness):
    _set_live(harness, "dodx_base", USED)
    _set_incoming(harness, "dodx_base")
    _add_caller(harness, "denver", 27017)
    code = harness.main("--hosts", "denver", *harness.stage_args("--allow-dropped-natives", "  "))
    assert "needs a reason" in str(code)
    assert harness.fleet.puts == []
    code = harness.main("--hosts", "denver",
                        *harness.stage_args("--allow-dropped-natives", "caller retired tonight"))
    assert code in (0, None)
    (wave,) = harness.waves()
    assert wave["dropped_natives"] == "caller retired tonight"


def test_an_unreadable_host_refuses_rather_than_passes(harness, capsys):
    _set_live(harness, "dodx_base", USED)
    _set_incoming(harness, "dodx_base", USED)
    harness.fleet.exec_fail_if = lambda hk, cmd: hk == "dallas" and "@@PORT" in cmd
    code = harness.main("--hosts", "denver,dallas", *harness.stage_args())
    assert "could not read every target" in str(code)
    assert harness.fleet.puts == []


def test_an_instance_with_no_plugins_is_an_error_not_a_pass(harness):
    _set_incoming(harness, "dodx_base")
    (harness.fleet.instance("denver", 27016) / PLUGINS / PLUGIN).unlink()
    findings, errors = sw.dropped_natives(["denver"], [_artifact(harness)])
    assert findings == []
    assert [(hk, p) for hk, p, _, msg in errors if "no live plugins" in msg] == [("denver", 27016)]


def test_a_plugin_in_the_same_wave_is_judged_by_its_incoming_build(harness, tmp_path):
    _set_live(harness, "dodx_base", USED)
    _set_incoming(harness, "dodx_base")
    _add_caller(harness, "denver", 27017)
    fixed = tmp_path / "local" / CALLER
    fixed.write_bytes(sw.natgate._synth_amxx(["register_plugin", "dodx_base"]))
    arts = d2f.build_artifacts([str(harness.module), str(fixed)], override_remote=None)
    assert sw.dropped_natives(["denver"], arts) == ([], [])
    # Control: the module alone, against the same fleet, is a finding.
    findings, errors = sw.dropped_natives(["denver"], [_artifact(harness)])
    assert errors == []
    assert findings == [("denver", 27017, CALLER, [(USED, MODULE)])]


def test_a_plugin_only_wave_does_not_run_this_gate(harness):
    assert sw._wave_modules(
        d2f.build_artifacts([str(_plugin_file(harness))], override_remote=None)) == {}


def _artifact(h):
    return d2f.build_artifacts([str(h.module)], override_remote=None)[0]


def _plugin_file(h):
    f = h.module.parent / PLUGIN
    f.write_bytes(h.plugin)
    return f
