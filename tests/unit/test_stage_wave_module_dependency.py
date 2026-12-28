"""stage-wave.py refuses a plugin build onto an instance whose module it cannot work with.

KTPMatchHandler 0.10.192 turns TLS verification on. On an instance still running
the old curl module every Discord and AC call then fails with code 77 until the
next swap, and nothing on the host says "wrong module". The native gate cannot
see it, because the natives resolve on the old module too. So the stage reads
each target's live module (or takes the one staged in the same wave) and
refuses, naming the instances, unless it is an approved build.

Runs against `fake_fleet.FakeFleet`; nothing touches a host.
"""

from __future__ import annotations

import struct
import zlib

import pytest

from tests.unit.stage_harness import harness, load, md5  # noqa: F401

sw = load("stage_wave_module_dependency", "stage-wave.py")

PLUGINS = "serverfiles/dod/addons/ktpamx/plugins"
MODULES = "serverfiles/dod/addons/ktpamx/modules"
CURL = "amxxcurl_ktp_i386.so"
MH = "KTPMatchHandler.amxx"
OLD_CURL = b"\x7fELF-curl-1.3"
NEW_CURL = b"\x7fELF-curl-1.4.0"
SOAK = ("newyork", 27019)


def fake_amxx(display, version):
    """A minimal XXMA container whose AMX image holds register_plugin's adjacent literals."""
    cells = b"".join(bytes([ord(c), 0, 0, 0]) for c in f"{display}\0{version}\0")
    image = zlib.compress(b"\0" * 64 + cells + b"\0" * 64)
    header = struct.pack("<IHB", 0x414D5858, 0x0300, 1)
    section = struct.pack("<BIIII", 4, len(image), len(cells) + 128, 4096, 7 + 17)
    return header + section + image


@pytest.fixture
def dep(harness, monkeypatch):
    """The real table's shape, with the allowed md5 set to bytes this test can write."""
    monkeypatch.setattr(sw, "MODULE_DEPENDENCIES",
                        tuple(d._replace(allowed_md5=frozenset({md5(NEW_CURL)}))
                              for d in sw.MODULE_DEPENDENCIES))
    # A curl `.so` in the wave also trips the dropped-native gate, which these fakes cannot feed.
    monkeypatch.setattr(sw, "dropped_natives", lambda hks, arts, pf=None: ([], []))
    for hk, info in sw.d2f.SERVERS.items():
        for p in info["ports"]:
            harness.fleet.write(hk, p, f"{MODULES}/{CURL}",
                                NEW_CURL if (hk, p) == SOAK else OLD_CURL)
    return harness


def plugin(h, name, display, version):
    path = h.module.parent / name
    path.write_bytes(fake_amxx(display, version))
    return path


def stage(h, *paths, extra=()):
    argv = []
    for p in paths:
        argv += ["-f", str(p)]
    return h.main(*argv, "--allow-missing-base", "--allow-unreconciled",
                  "--allow-unresolved-natives", "--no-runner-check", *extra)


def every_instance():
    return [(hk, p) for hk, info in sw.d2f.SERVERS.items() for p in info["ports"]]


def test_the_real_table_pins_matchhandler_0_10_192_to_curl_1_4_x():
    d, = [d for d in sw.MODULE_DEPENDENCIES if d.plugin == MH]
    assert (d.plugin, d.min_version, d.module) == (MH, "0.10.192", CURL)
    assert d.allowed_md5 == frozenset({"cdbb655bd66d58075eedca627ceffd01", "2d6bae678c22db65660645b6d7f57a69", "ea35613d9341606d5a0189ed24993eac"})
    assert "6de9919edc2aa3a0abf39e0868fe580c" not in d.allowed_md5


def test_a_mixed_fleet_refuses_and_names_every_instance_on_the_old_module(dep, capsys):
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192"))
    err = capsys.readouterr().err
    assert "Aborting (nothing staged)" in str(code)
    bad = [i for i in every_instance() if i != SOAK]
    for hk, p in bad:
        assert f"[{hk}:{p}] {MH} needs an approved {CURL}; it has {md5(OLD_CURL)}" in err
    assert f"[{SOAK[0]}:{SOAK[1]}]" not in err
    assert len(bad) == err.count("needs an approved")
    assert dep.staged() == [] and dep.waves() == []


def test_all_instances_on_the_approved_module_stage(dep):
    for hk, p in every_instance():
        dep.fleet.write(hk, p, f"{MODULES}/{CURL}", NEW_CURL)
    assert stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192")) in (0, None)
    assert len(dep.staged()) == len(every_instance())
    (wave,) = dep.waves()
    assert wave["module_mismatch"] is None


def test_a_later_matchhandler_is_held_to_the_same_module(dep):
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.11.3"))
    assert "Aborting (nothing staged)" in str(code)
    assert dep.staged() == []


def test_the_soak_instance_alone_passes(dep):
    code = dep.main("--hosts", SOAK[0], "--ports", str(SOAK[1]),
                    "-f", str(plugin(dep, MH, "KTP Match Handler", "0.10.192")),
                    "--allow-missing-base", "--allow-unreconciled",
                    "--allow-unresolved-natives", "--no-runner-check")
    assert code in (0, None)
    assert dep.staged() == [f"{SOAK[0]}:{SOAK[1]}:{PLUGINS}/{MH}.new"]


def test_an_older_matchhandler_is_unaffected(dep):
    assert stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.191")) in (0, None)
    assert len(dep.staged()) == len(every_instance())


def test_other_plugins_are_unaffected(dep):
    assert stage(dep, plugin(dep, "ktp_cvar.amxx", "KTP Cvar Checker", "9.9.9")) in (0, None)
    assert len(dep.staged()) == len(every_instance())


def test_the_approved_module_in_the_same_wave_satisfies_it(dep):
    curl = dep.module.parent / CURL
    curl.write_bytes(NEW_CURL)
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192"), curl)
    assert code in (0, None)
    assert len(dep.staged()) == 2 * len(every_instance())


def test_an_unapproved_module_in_the_same_wave_does_not(dep):
    curl = dep.module.parent / CURL
    curl.write_bytes(b"\x7fELF-curl-unreviewed")
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192"), curl)
    assert "Aborting (nothing staged)" in str(code)
    assert dep.staged() == []


def test_an_absent_module_refuses(dep, capsys):
    for hk, p in every_instance():
        dep.fleet.write(hk, p, f"{MODULES}/{CURL}", NEW_CURL)
    (dep.fleet.instance("denver", 27016) / MODULES / CURL).unlink()
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192"))
    assert "Aborting (nothing staged)" in str(code)
    assert f"[denver:27016] {MH} needs an approved {CURL}; it has ABSENT" in capsys.readouterr().err


def test_an_unreadable_host_is_fatal_not_a_pass(dep):
    for hk, p in every_instance():
        dep.fleet.write(hk, p, f"{MODULES}/{CURL}", NEW_CURL)
    dep.fleet.exec_fail_if = lambda hk, cmd: hk == "dallas" and CURL in cmd
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192"))
    assert "could not establish every target's module build" in str(code)
    assert dep.staged() == []


def test_an_unreadable_plugin_version_is_fatal(dep, tmp_path):
    junk = tmp_path / "local" / MH
    junk.write_bytes(b"not an amxx")
    code = stage(dep, junk)
    assert "could not establish every target's module build" in str(code)
    assert dep.staged() == []


def test_the_override_needs_a_reason(dep):
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192"),
                 extra=("--allow-module-mismatch", "  "))
    assert "needs a reason" in str(code)
    assert dep.staged() == []


def test_the_override_stages_and_records_its_reason(dep):
    code = stage(dep, plugin(dep, MH, "KTP Match Handler", "0.10.192"),
                 extra=("--allow-module-mismatch", "module wave lands the same night"))
    assert code in (0, None)
    assert len(dep.staged()) == len(every_instance())
    (wave,) = dep.waves()
    assert wave["module_mismatch"] == "module wave lands the same night"


@pytest.mark.parametrize("text,want", [("0.10.192", (0, 10, 192)), ("0.10.192-dev", (0, 10, 192)),
                                       ("1.4", (1, 4)), ("", None), (None, None), ("v1", None)])
def test_version_tuple(text, want):
    assert sw.version_tuple(text) == want


def test_version_order_is_numeric_not_lexical():
    assert sw.version_tuple("0.10.192") > sw.version_tuple("0.10.99")
    assert sw.version_tuple("0.10.192") < sw.version_tuple("0.11.0")
