"""stage-wave.py refuses a plugin built against the certificate-verifying ktp_discord.inc
onto an instance whose curl module cannot verify.

The include's consumers (KTPHLTVRecorder, KTPCvarChecker, KTPFileChecker,
KTPAdminAudit) version themselves, not the include, so no version floor can say
which include a build used. The include's TLS helper does: it is a function, and
every fleet plugin is compiled with debug symbols, so its name is in the debug
block of any build that uses it. These tests build AMX images with a real debug
block layout and run the gate against `fake_fleet.FakeFleet`; nothing touches a host.
"""

from __future__ import annotations

import struct
import zlib

import pytest

from tests.unit.stage_harness import harness, load, md5  # noqa: F401

sw = load("stage_wave_discord_tls_dependency", "stage-wave.py")

MODULES = "serverfiles/dod/addons/ktpamx/modules"
CURL = "amxxcurl_ktp_i386.so"
OLD_CURL = b"\x7fELF-curl-1.3"
NEW_CURL = b"\x7fELF-curl-1.4.0"
SOAK = ("newyork", 27019)
MARKER = "ktp_discord_curl_tls"

CONSUMERS = [
    ("KTPHLTVRecorder.amxx", "KTP HLTV Recorder", "1.10.1"),
    ("ktp_cvar.amxx", "KTP Cvar Checker", "7.20"),
    ("ktp_file.amxx", "KTP File Checker", "2.4"),
    ("KTPAdminAudit.amxx", "KTP Admin Audit", "2.9.1"),
]
OLD_INCLUDE = ["ktp_discord_curl_post", "ktp_discord_curl_callback", "plugin_init"]
NEW_INCLUDE = OLD_INCLUDE + [MARKER, "ktp_discord_curl_start"]
CURL_NATIVES = ["curl_easy_init", "curl_easy_setopt", "curl_easy_perform"]


def debug_block(symbols, files=("plugin.sma", "include/ktp_discord.inc")):
    """A Pawn debug block: header, file table, line table, symbol table."""
    body = b"".join(struct.pack("<I", i) + f.encode() + b"\0" for i, f in enumerate(files))
    body += struct.pack("<II", 0, 1) * 2
    for i, name in enumerate(symbols):
        dim = 1 if i == 0 else 0  # one array symbol, so the dim records are walked
        body += struct.pack("<IhIIbbh", 0, 0, 0, 0, 9, 0, dim) + name.encode() + b"\0"
        body += struct.pack("<hI", 0, 32) * dim
    header = struct.pack("<iHBBhhhhhhh", 22 + len(body), 0xF1EF, 8, 8, 0,
                         len(files), 2, len(symbols), 0, 0, 0)
    return header + body


def amx_image(display, version, symbols=None, natives=()):
    """An AMX image with a natives table, register_plugin's literals and, optionally, debug symbols."""
    hdr_len = 56
    table = names = b""
    names_at = hdr_len + 8 * len(natives)
    for n in natives:
        table += struct.pack("<Ii", 0, names_at + len(names))
        names += n.encode() + b"\0"
    cells = b"".join(bytes([ord(c), 0, 0, 0]) for c in f"{display}\0{version}\0")
    body = table + names + b"\0" * 16 + cells + b"\0" * 64
    size = hdr_len + len(body)
    flags = sw.AMX_FLAG_DEBUG if symbols is not None else 0
    header = struct.pack("<iHBBhh", size, 0xF1E0, 8, 8, flags, 8 if natives else 0)
    header += struct.pack("<11i", 0, 0, 0, 0, 0, 0, hdr_len, hdr_len + 8 * len(natives), 0, 0, 0)
    assert len(header) == hdr_len
    return header + body + (debug_block(symbols) if symbols is not None else b"")


def amxx(image):
    packed = zlib.compress(image)
    header = struct.pack("<IHB", 0x414D5858, 0x0300, 1)
    section = struct.pack("<BIIII", 4, len(packed), len(image), 4096, 7 + 17)
    return header + section + packed


@pytest.fixture
def dep(harness, monkeypatch):
    """The real table, with the allowed md5 set to bytes this test can write."""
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


def plugin(h, name, display, version, symbols, natives=CURL_NATIVES):
    path = h.module.parent / name
    path.write_bytes(amxx(amx_image(display, version, symbols, natives)))
    return path


def stage(h, *paths, extra=()):
    argv = []
    for p in paths:
        argv += ["-f", str(p)]
    return h.main(*argv, "--allow-missing-base", "--allow-unreconciled",
                  "--allow-unresolved-natives", "--no-runner-check", *extra)


def every_instance():
    return [(hk, p) for hk, info in sw.d2f.SERVERS.items() for p in info["ports"]]


def all_on_new_curl(h):
    for hk, p in every_instance():
        h.fleet.write(hk, p, f"{MODULES}/{CURL}", NEW_CURL)


def test_the_real_table_binds_any_plugin_carrying_the_tls_helper_to_curl_1_4_0():
    d, = [d for d in sw.MODULE_DEPENDENCIES if d.debug_symbol]
    assert (d.plugin, d.min_version, d.module, d.debug_symbol) == ("*.amxx", None, CURL, MARKER)
    mh, = [d for d in sw.MODULE_DEPENDENCIES if d.plugin == "KTPMatchHandler.amxx"]
    assert d.allowed_md5 == mh.allowed_md5 == frozenset({"cdbb655bd66d58075eedca627ceffd01"})


def test_the_parser_reads_symbol_names_not_bytes():
    image = amx_image("X", "1.0", ["plugin_init", "my_" + MARKER, MARKER + "_old"])
    names = sw._debug_symbols(image)
    assert names == {"plugin_init", "my_" + MARKER, MARKER + "_old"}
    assert MARKER not in names


@pytest.mark.parametrize("image", [
    amx_image("X", "1.0", None),
    amx_image("X", "1.0", NEW_INCLUDE)[:-40],
    amx_image("X", "1.0", NEW_INCLUDE).replace(struct.pack("<H", 0xF1EF), b"\0\0"),
], ids=["no-debug-flag", "truncated", "bad-magic"])
def test_an_unreadable_debug_block_is_none_not_empty(image):
    assert sw._debug_symbols(image) is None


@pytest.mark.parametrize("name,display,version", CONSUMERS)
def test_a_consumer_built_with_the_verifying_include_refuses_on_the_old_module(
        dep, capsys, name, display, version):
    code = stage(dep, plugin(dep, name, display, version, NEW_INCLUDE))
    err = capsys.readouterr().err
    assert "Aborting (nothing staged)" in str(code)
    bad = [i for i in every_instance() if i != SOAK]
    for hk, p in bad:
        assert f"[{hk}:{p}] {name} needs an approved {CURL}; it has {md5(OLD_CURL)}" in err
    assert f"[{SOAK[0]}:{SOAK[1]}]" not in err
    assert len(bad) == err.count("needs an approved")
    assert f"a plugin built with {MARKER} needs {CURL}" in err
    assert dep.staged() == [] and dep.waves() == []


@pytest.mark.parametrize("name,display,version", CONSUMERS)
def test_a_consumer_built_with_the_old_include_is_unaffected(dep, name, display, version):
    assert stage(dep, plugin(dep, name, display, version, OLD_INCLUDE)) in (0, None)
    assert len(dep.staged()) == len(every_instance())


def test_the_whole_fleet_on_the_approved_module_stages(dep):
    all_on_new_curl(dep)
    paths = [plugin(dep, n, d, v, NEW_INCLUDE) for n, d, v in CONSUMERS]
    assert stage(dep, *paths) in (0, None)
    assert len(dep.staged()) == len(CONSUMERS) * len(every_instance())
    (wave,) = dep.waves()
    assert wave["module_mismatch"] is None


def test_the_soak_instance_alone_passes(dep):
    code = dep.main("--hosts", SOAK[0], "--ports", str(SOAK[1]),
                    "-f", str(plugin(dep, *CONSUMERS[0], NEW_INCLUDE)),
                    "--allow-missing-base", "--allow-unreconciled",
                    "--allow-unresolved-natives", "--no-runner-check")
    assert code in (0, None)
    assert len(dep.staged()) == 1


def test_the_approved_module_in_the_same_wave_satisfies_it(dep):
    curl = dep.module.parent / CURL
    curl.write_bytes(NEW_CURL)
    assert stage(dep, plugin(dep, *CONSUMERS[1], NEW_INCLUDE), curl) in (0, None)
    assert len(dep.staged()) == 2 * len(every_instance())


def test_a_lookalike_symbol_does_not_trigger(dep):
    symbols = OLD_INCLUDE + ["my_" + MARKER, MARKER + "_v2"]
    assert stage(dep, plugin(dep, *CONSUMERS[2], symbols)) in (0, None)
    assert len(dep.staged()) == len(every_instance())


def test_a_curl_plugin_with_no_debug_symbols_is_fatal_not_a_pass(dep, capsys):
    code = stage(dep, plugin(dep, *CONSUMERS[3], None))
    assert "could not establish every target's module build" in str(code)
    assert "no readable debug symbols" in capsys.readouterr().err
    assert dep.staged() == []


def test_a_plugin_with_no_debug_symbols_and_no_curl_is_unaffected(dep):
    path = plugin(dep, "KTPScoreTracker.amxx", "KTP Score Tracker", "1.0", None,
                  natives=["register_plugin", "log_amx"])
    assert stage(dep, path) in (0, None)
    assert len(dep.staged()) == len(every_instance())


def test_the_override_stages_and_records_its_reason(dep):
    code = stage(dep, plugin(dep, *CONSUMERS[0], NEW_INCLUDE),
                 extra=("--allow-module-mismatch", "curl wave lands the same night"))
    assert code in (0, None)
    assert len(dep.staged()) == len(every_instance())
    (wave,) = dep.waves()
    assert wave["module_mismatch"] == "curl wave lands the same night"


def test_matchhandler_reports_each_instance_once(dep, capsys):
    """MatchHandler matches both rows; a build carrying the helper is still one line per instance."""
    path = plugin(dep, "KTPMatchHandler.amxx", "KTP Match Handler", "0.10.192", NEW_INCLUDE)
    code = stage(dep, path)
    err = capsys.readouterr().err
    assert "Aborting (nothing staged)" in str(code)
    assert err.count("needs an approved") == len(every_instance()) - 1
    assert "KTPMatchHandler.amxx 0.10.192+ needs" in err
    assert f"a plugin built with {MARKER} needs" in err


def test_a_missing_local_artifact_is_an_error_not_a_crash(tmp_path):
    class Art:
        basename = "ktp_file.amxx"
        local_path = str(tmp_path / "gone.amxx")
    dep, = [d for d in sw.MODULE_DEPENDENCIES if d.debug_symbol]
    applies, why = sw._dep_applies(dep, Art())
    assert applies is False and "not readable" in why
