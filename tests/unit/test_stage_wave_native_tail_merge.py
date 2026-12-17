"""The native-resolution gate sees a core native the linker tail-merged away.

FileChecker 2.12 was refused on 2026-12-14 over `strtolower`, which the live
core registers but stores only as the tail of `mb_strtolower\\0`, so no token
equals it, and the live FileChecker never called it. The gate now reads the
modules' AMX_NATIVE_INFO tables for a name still missing after the tokens and
the baseline. A native no table registers must still refuse.

Runs against `fake_fleet.FakeFleet`; nothing touches a host.
"""

from __future__ import annotations

from tests.unit.stage_harness import (PLUGIN, PLUGIN_NATIVES, PLUGINS,  # noqa: F401
                                      harness, load)

sw = load("stage_wave_native_tail_merge", "stage-wave.py")
natgate = sw.natgate

CORE = "ktpamx_i386.so"
DLLS = "serverfiles/dod/addons/ktpamx/dlls"
CORE_NATIVES = ["mb_strtolower", "strtolower", "register_plugin", "get_user_name"]
MERGED = {"strtolower": "mb_strtolower"}
# Enough plain identifiers that the provider set clears PROVIDER_FLOOR.
FILLER = [f"core_filler_{i:03d}" for i in range(natgate.PROVIDER_FLOOR + 20)]
ABSENT = "ktp_native_nobody_registers"
DENVER = ["denver"]


def _core(names=CORE_NATIVES, merged=MERGED):
    return natgate._synth_so(names, merged=merged, strings=FILLER)


def _field_core(h, blob=None):
    blob = _core() if blob is None else blob
    for hk, info in sw.d2f.SERVERS.items():
        for p in info["ports"]:
            h.fleet.write(hk, p, f"{DLLS}/{CORE}", blob)


def _incoming(h, natives):
    path = h.module.parent / PLUGIN
    path.write_bytes(natgate._synth_amxx(natives))
    return path


def _stage(h, path, *extra):
    return h.main("--hosts", "denver", "-f", str(path), "--allow-missing-base",
                  "--allow-unreconciled", "--no-runner-check", *extra)


def _refused(code):
    return "Aborting (nothing staged)" in str(code)


def test_the_premise_strtolower_is_in_no_token(tmp_path):
    so = tmp_path / CORE
    so.write_bytes(_core())
    assert "strtolower" not in natgate.module_tokens(str(so))
    assert "mb_strtolower" in natgate.module_tokens(str(so))
    assert "strtolower" in natgate.registered_natives(str(so))


def test_a_tail_merged_core_native_resolves(harness, capsys):
    _field_core(harness)
    path = _incoming(harness, PLUGIN_NATIVES + ["strtolower"])
    code = _stage(harness, path)
    out = capsys.readouterr()
    assert code in (0, None), out.err
    assert "every native resolves" in out.out
    assert len(harness.staged()) == 5
    (wave,) = harness.waves()
    assert wave["allowed_natives"] is None and wave["natives_gate_skipped"] is False


def test_without_the_registration_table_the_same_wave_is_refused(harness, monkeypatch, capsys):
    # The fix is what makes the case above pass: take the table read away and it refuses.
    _field_core(harness)
    monkeypatch.setattr(natgate, "instance_registered_natives",
                        lambda run, sftp, home, inst, cache: (set(), None))
    code = _stage(harness, _incoming(harness, PLUGIN_NATIVES + ["strtolower"]))
    assert _refused(code)
    assert f"{PLUGIN}: strtolower" in capsys.readouterr().err


def test_a_native_no_module_registers_is_still_refused(harness, capsys):
    _field_core(harness)
    code = _stage(harness, _incoming(harness, PLUGIN_NATIVES + ["strtolower", ABSENT]))
    err = capsys.readouterr().err
    assert _refused(code)
    # Only the absent one is named; strtolower resolved.
    assert f"[denver:27015] {PLUGIN}: {ABSENT}" in err
    assert "strtolower" not in err.split("FATAL", 1)[1].split("AMXX resolves", 1)[0]
    assert harness.staged() == [] and harness.waves() == []


def test_a_suffix_of_a_registered_name_is_not_enough(harness, capsys):
    # `tolower` is a tail of `mb_strtolower` in the binary, but nothing registers it.
    _field_core(harness)
    code = _stage(harness, _incoming(harness, PLUGIN_NATIVES + ["tolower"]))
    assert _refused(code)
    assert f"{PLUGIN}: tolower" in capsys.readouterr().err


def test_the_table_read_registers_only_what_an_entry_points_at(tmp_path):
    # A plain literal is the token half's business; the table read must not add it.
    so = tmp_path / CORE
    so.write_bytes(natgate._synth_so(CORE_NATIVES, merged=MERGED, strings=FILLER + [ABSENT],
                                     via_symbol=["register_plugin"]))
    assert natgate.registered_natives(str(so)) == set(CORE_NATIVES)


def test_an_unreadable_module_is_an_error_not_a_pass(harness, monkeypatch):
    _field_core(harness)
    monkeypatch.setattr(natgate, "instance_registered_natives",
                        lambda run, sftp, home, inst, cache: (set(), "download: boom"))
    code = _stage(harness, _incoming(harness, PLUGIN_NATIVES + ["strtolower"]))
    assert "could not resolve natives on every target" in str(code)
    assert harness.staged() == []


def test_allow_native_lets_one_name_through_and_records_it(harness, capsys):
    _field_core(harness)
    path = _incoming(harness, PLUGIN_NATIVES + [ABSENT])
    code = _stage(harness, path, "--allow-native", ABSENT)
    assert code in (0, None), capsys.readouterr().err
    assert len(harness.staged()) == 5
    (wave,) = harness.waves()
    assert wave["allowed_natives"] == [ABSENT]
    assert wave["natives_gate_skipped"] is False


def test_allow_native_does_not_cover_a_second_name(harness, capsys):
    _field_core(harness)
    other = "ktp_another_missing_native"
    code = _stage(harness, _incoming(harness, PLUGIN_NATIVES + [ABSENT, other]),
                  "--allow-native", ABSENT)
    err = capsys.readouterr().err
    assert _refused(code)
    assert f"{PLUGIN}: {other}" in err and f"{PLUGIN}: {ABSENT}" not in err
    assert harness.staged() == []


def test_allow_native_rejects_a_list_and_the_blanket_flag(harness):
    _field_core(harness)
    path = _incoming(harness, PLUGIN_NATIVES)
    assert "one native name per flag" in str(_stage(harness, path, "--allow-native", "a,b"))
    assert "Pick one" in str(_stage(harness, path, "--allow-native", ABSENT,
                                    "--allow-unresolved-natives"))
    assert harness.fleet.puts == []


def test_the_blanket_skip_is_recorded(harness):
    _field_core(harness)
    code = _stage(harness, _incoming(harness, PLUGIN_NATIVES + [ABSENT]),
                  "--allow-unresolved-natives")
    assert code in (0, None)
    (wave,) = harness.waves()
    assert wave["natives_gate_skipped"] is True and wave["allowed_natives"] is None


# -- the dropped-native gate reads the same tables --------------------------

def test_a_core_that_drops_a_tail_merged_native_a_plugin_calls_is_refused(harness, tmp_path):
    _field_core(harness)
    caller = "ktp_file.amxx"
    harness.fleet.write("denver", 27017, f"{PLUGINS}/{caller}",
                        natgate._synth_amxx(["register_plugin", "strtolower"]))
    incoming = tmp_path / "local" / CORE
    # mb_strtolower survives, so the token set is unchanged; only the table entry goes.
    incoming.write_bytes(natgate._synth_so(["mb_strtolower", "register_plugin", "get_user_name"],
                                           strings=FILLER))
    assert natgate.module_tokens(str(incoming)) >= {"mb_strtolower"}
    arts = sw.d2f.build_artifacts([str(incoming)], override_remote=None)
    findings, errors = sw.dropped_natives(DENVER, arts)
    assert errors == []
    assert findings == [("denver", 27017, caller, [("strtolower", CORE)])]
