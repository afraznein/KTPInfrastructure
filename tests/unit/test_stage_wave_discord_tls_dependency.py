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

import os
import pathlib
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


def test_the_real_table_binds_any_plugin_carrying_the_tls_helper_to_curl_1_4_x():
    d, = [d for d in sw.MODULE_DEPENDENCIES if d.debug_symbol]
    assert (d.plugin, d.min_version, d.module, d.debug_symbol) == ("*.amxx", None, CURL, MARKER)
    mh, = [d for d in sw.MODULE_DEPENDENCIES if d.plugin == "KTPMatchHandler.amxx"]
    assert d.allowed_md5 == mh.allowed_md5 == frozenset({"cdbb655bd66d58075eedca627ceffd01", "2d6bae678c22db65660645b6d7f57a69", "ea35613d9341606d5a0189ed24993eac"})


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


class Art:
    def __init__(self, path, basename=None):
        self.local_path = str(path)
        self.basename = basename or path.name
        self.remote_dir = "serverfiles/dod/addons/ktpamx/plugins"
        self.md5 = md5(path.read_bytes())


def _no_host(*_a, **_k):
    raise AssertionError("a gate contacted a host")


def no_header(image):
    return zlib.compress(image)


def corrupt_section(image):
    blob = bytearray(amxx(image))
    blob[7 + 17 + 2:7 + 17 + 12] = b"\xff" * 10
    return bytes(blob)


def second_section_corrupt(image):
    """Two sections declared; the first inflates, the second does not."""
    packed = zlib.compress(image)
    header = struct.pack("<IHB", 0x414D5858, 0x0300, 2)
    body_at = 7 + 2 * 17
    first = struct.pack("<BIIII", 4, len(packed), len(image), 4096, body_at)
    second = struct.pack("<BIIII", 8, 16, len(image), 4096, body_at + len(packed))
    return header + first + second + packed + b"\xff" * 16


BROKEN = [no_header, corrupt_section, second_section_corrupt]


@pytest.mark.parametrize("breaker", BROKEN, ids=lambda f: f.__name__)
def test_a_plugin_the_gate_cannot_read_is_refused_not_passed(tmp_path, monkeypatch, breaker):
    """The include's consumers are exactly the plugins a broken read would wave through."""
    path = tmp_path / "KTPHLTVRecorder.amxx"
    path.write_bytes(breaker(amx_image(*CONSUMERS[0][1:], NEW_INCLUDE, natives=CURL_NATIVES)))
    monkeypatch.setattr(sw, "_run_per_host", _no_host)
    d, = [d for d in sw.MODULE_DEPENDENCIES if d.debug_symbol]
    applies, why = sw._dep_applies(d, Art(path))
    assert applies is False and why and "not readable" in why
    findings, errors = sw.module_dependencies(["newyork"], [Art(path)])
    assert findings == [] and len(errors) == 1 and "not readable" in errors[0][3]


@pytest.mark.parametrize("breaker", BROKEN, ids=lambda f: f.__name__)
def test_staging_a_plugin_the_gate_cannot_read_stages_nothing(dep, capsys, breaker):
    path = dep.module.parent / "KTPHLTVRecorder.amxx"
    path.write_bytes(breaker(amx_image(*CONSUMERS[0][1:], NEW_INCLUDE, natives=CURL_NATIVES)))
    all_on_new_curl(dep)
    code = stage(dep, path)
    assert "could not establish every target's module build" in str(code)
    assert "local artifact not readable" in capsys.readouterr().err
    assert dep.staged() == [] and dep.waves() == []


@pytest.mark.parametrize("breaker", BROKEN, ids=lambda f: f.__name__)
def test_the_native_gates_refuse_a_plugin_they_cannot_read(tmp_path, monkeypatch, breaker):
    path = tmp_path / "ktp_file.amxx"
    path.write_bytes(breaker(amx_image("KTP File Checker", "2.4", OLD_INCLUDE, natives=CURL_NATIVES)))
    monkeypatch.setattr(sw, "_connect", _no_host)
    monkeypatch.setattr(sw, "_run_per_host", _no_host)
    findings, errors = sw.native_resolution(["newyork"], [Art(path)])
    assert findings == [] and [e[2] for e in errors] == ["ktp_file.amxx"]
    assert "not readable" in errors[0][3]
    curl = tmp_path / CURL
    curl.write_bytes(NEW_CURL + b" curl_easy_init curl_easy_setopt curl_easy_perform")
    so = Art(curl)
    so.remote_dir = MODULES
    findings, errors = sw.dropped_natives(["newyork"], [Art(path), so])
    assert findings == [] and "ktp_file.amxx" in [e[2] for e in errors]
    assert any("not readable" in e[3] for e in errors)


@pytest.mark.parametrize("symbols", [OLD_INCLUDE, None], ids=["old-include", "no-debug"])
def test_a_readable_plugin_without_the_helper_passes_with_no_host_contact(
        tmp_path, monkeypatch, symbols):
    path = tmp_path / "KTPScoreTracker.amxx"
    path.write_bytes(amxx(amx_image("KTP Score Tracker", "1.0", symbols,
                                    natives=["register_plugin", "log_amx"])))
    monkeypatch.setattr(sw, "_run_per_host", _no_host)
    monkeypatch.setattr(sw, "_connect", _no_host)
    assert sw.amxx_unreadable(str(path)) is None
    assert sw.module_dependencies(["newyork"], [Art(path)]) == ([], [])


_REAL = os.environ.get("KTP_REAL_AMXX_DIR")


@pytest.mark.skipif(not _REAL, reason="set KTP_REAL_AMXX_DIR to a directory of compiled plugins")
def test_real_compiled_plugins_read_whole(monkeypatch):
    """Compiled builds are not checked in; point this at a plugin directory to run it."""
    monkeypatch.setattr(sw, "_run_per_host", _no_host)
    paths = sorted(pathlib.Path(_REAL).glob("*.amxx"))
    assert paths
    d, = [d for d in sw.MODULE_DEPENDENCIES if d.debug_symbol]
    for p in paths:
        assert sw.amxx_unreadable(str(p)) is None, p.name
        applies, why = sw._dep_applies(d, Art(p))
        assert why is None, (p.name, why)
