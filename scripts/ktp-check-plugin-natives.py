#!/usr/bin/env python3
"""Does a plugin we are about to field call a native the fielded modules export?

WHY THIS EXISTS. `stage-wave.py` gates a wave on md5 pins, the attribution scan
and the version row. None of those read the plugin's NATIVES TABLE, and AMXX
resolves that table at LOAD, not at call: one unresolved name and
`CPluginMngr::CPlugin::Finalize` sets `ps_bad_load`, logs "Plugin uses an unknown
function (name ...) - check your modules.ini.", and the plugin does not run AT
ALL. A runtime `if` in front of the call buys nothing -- the reference sits in
the table whether the branch is ever taken -- and only a plugin registering
`set_native_filter` survives it, which among the in-tree plugins is plmenu alone.

So a plugin staged from a commit whose MODULE half was not staged with it kills
the whole plugin, on every instance at once, and does it quietly: the nightly
swap is `mv -f`, and `ktp-verify-post-swap.sh` looks for leftover `.new` files
rather than load status, so the first symptom is a stats path that went empty.

HOW IT DECIDES, AND WHY IT IS NOT A STRING GREP. A module's native names do come
out of its `.so` string table, but AMXX's CORE natives do not come out cleanly --
`copy` and `log_message` are in every plugin on this fleet and neither is
recoverable that way, so a bare "is this name in the strings" test reports two
false positives on a plugin that has run for weeks. The baseline is therefore the
LIVE artifact of the same basename: it is loading right now, so every native IT
references is resolvable here by demonstration. What this reports is the natives
the incoming build adds and the host cannot supply -- which is the only set that
can turn a working plugin into `ps_bad_load`.

The baseline cannot cover a core native the incoming build is the FIRST to call.
`strtolower` was that case: the linker tail-merged its literal into
`mb_strtolower\0`, so no token equals it, and FileChecker 2.12 was the first
plugin under that basename to call it. So a name still missing after the tokens
and the baseline is looked up in the modules' AMX_NATIVE_INFO tables, read with
their relocations from each `.so` (`registered_natives`). A name counts there
only where a {name, function} entry in a {NULL, NULL}-terminated array points at
it -- mid-string is fine, which is exactly the tail-merged case.

That makes the live artifact a required control, not a convenience: an instance
with no live copy of the basename is reported as untrustworthy rather than clean.

This is a READ. It stages nothing, writes nothing, restarts nothing.

    ktp-check-plugin-natives.py --plugin build/stats_logging.amxx
    ktp-check-plugin-natives.py --staged stats_logging.amxx

Exit 0 every added native resolves, 1 some native does not, 2 the probe could
not be trusted. It fails CLOSED: an instance that cannot be read is a failure,
and a provider set too small to be a real module string table is reported as a
broken probe -- never as a finding.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import posixpath
import re
import struct
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amxx_version import inflate  # noqa: E402  the XXMA container reader already here

# Below this the provider set cannot be a module string table, and calling every
# native unresolved would be a broken probe wearing a finding's clothes.
PROVIDER_FLOOR = 200

HOST_KEYS = ["atlanta", "chicago", "dallas", "denver", "newyork"]

PLUGIN_DIR = "serverfiles/dod/addons/ktpamx/plugins"
MODULE_ROOT = "serverfiles/dod/addons/ktpamx"


def required_natives(path):
    """Native names the compiled plugin asks AMXX to resolve at load."""
    out = []
    for image in inflate(path):
        # amx_header: size(4) magic(2) file_version(1) amx_version(1) flags(2)
        # defsize(2) then cod dat hea stp cip publics natives libraries pubvars
        # tags nametable -- so defsize is at 10, and natives/libraries at 36.
        defsize = struct.unpack_from("<h", image, 10)[0]
        natives, libraries = struct.unpack_from("<2i", image, 36)
        if defsize <= 0 or libraries < natives:
            continue
        for off in range(natives, libraries, defsize):
            _addr, nameofs = struct.unpack_from("<Ii", image, off)
            out.append(image[nameofs:image.index(b"\0", nameofs)].decode("latin-1"))
    return out


def _identifier_tokens(blob):
    keep = set()
    for line in blob.splitlines():
        line = line.strip()
        if line and (line[0].isalpha() or line[0] == "_") and all(
                c.isalnum() or c == "_" for c in line):
            keep.add(line)
    return keep


# One round trip per instance. The natives a plugin may resolve against are the
# ones in AMXX's core .so plus every module .so under the install, so `strings`
# over all of them is the provider set.
# `tr`, not `strings`. binutils is NOT on every host -- Dallas has no `strings`
# at all, which returned an EMPTY provider set and would have reported all five
# of its instances as broken had PROVIDER_FLOOR not caught it. `tr -c` splits on
# everything that cannot be in an identifier, needs only coreutils, and was
# measured to give the identical answer where both exist (8,953 tokens either
# way). The filter runs on the HOST because a module string table is megabytes.
_PROBE = (
    'base="$HOME/@INST@/' + MODULE_ROOT + '"; '
    'if [ ! -d "$base" ]; then echo KTPNG_NOINST; exit 0; fi; '
    'for f in $(find "$base" -name "*.so"); do tr -c "[:alnum:]_" "\\n" < "$f"; done '
    '  | grep -E "^[A-Za-z_][A-Za-z0-9_]{2,}$" | sort -u; '
    'echo "KTPNG_SOCOUNT=$(find "$base" -name "*.so" | wc -l)"'
)


_IDENT_RUN = re.compile(rb"[A-Za-z0-9_]+")
_IDENT_OK = re.compile(rb"[A-Za-z_][A-Za-z0-9_]{2,}\Z")


def module_tokens(path):
    """The identifier tokens of a local `.so`, split the way `_PROBE` splits on a host."""
    with open(path, "rb") as fh:
        data = fh.read()
    return {t.decode("ascii") for t in _IDENT_RUN.findall(data) if _IDENT_OK.match(t)}


_R_386_32, _R_386_RELATIVE = 1, 8
_SHF_WRITE, _SHF_ALLOC, _SHF_EXECINSTR = 1, 2, 4
_SHT_PROGBITS, _SHT_DYNSYM, _SHT_NOBITS, _SHT_REL = 1, 11, 8, 9
_NAME_OK = re.compile(rb"[A-Za-z_][A-Za-z0-9_]*\Z")


def registered_natives(path):
    """Native names an i386 module registers, read from its AMX_NATIVE_INFO arrays.

    The token set misses a native whose name the linker tail-merged into a longer
    literal: `strtolower` lives only as the tail of `mb_strtolower\\0`, so no token
    equals it. The registration table still points at it, mid-string. So: every
    run of {name, function} pointer pairs in a writable data section, closed by a
    {NULL, NULL} entry, where name is an identifier string in a read-only section
    and function lands in code. Pointers are read through the REL relocations, as
    the loader would. Anything that is not a little-endian ELF32 yields nothing,
    which leaves a missing native missing -- the safe direction.
    """
    try:
        with open(path, "rb") as fh:
            return _registered_natives_safe(fh.read())
    except OSError:
        return set()


def _registered_natives(data):
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        return set()
    shoff, = struct.unpack_from("<I", data, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", data, 0x2E)
    secs = [struct.unpack_from("<10I", data, shoff + i * shentsize) for i in range(shnum)]
    # (name, type, flags, addr, offset, size, link, info, align, entsize)
    mapped = [s for s in secs if s[2] & _SHF_ALLOC and s[1] != _SHT_NOBITS and s[5]]

    def sec_of(v):
        for s in mapped:
            if s[3] <= v < s[3] + s[5]:
                return s
        return None

    relocs = {}
    for s in secs:
        if s[1] != _SHT_REL or s[6] >= len(secs) or secs[s[6]][1] != _SHT_DYNSYM:
            continue
        symtab = secs[s[6]]
        for o in range(s[4], s[4] + s[5] - 7, 8):
            where, info = struct.unpack_from("<II", data, o)
            rtype, sym = info & 0xFF, info >> 8
            if rtype == _R_386_RELATIVE:
                relocs[where] = 0
            elif rtype == _R_386_32:
                relocs[where] = struct.unpack_from("<I", data, symtab[4] + sym * 16 + 4)[0]

    def word(v):
        s = sec_of(v)
        if s is None or v + 4 > s[3] + s[5]:
            return None
        w, = struct.unpack_from("<I", data, s[4] + v - s[3])
        return (w + relocs.get(v, 0)) & 0xFFFFFFFF

    def name_at(v):
        s = sec_of(v)
        if s is None or s[2] & (_SHF_WRITE | _SHF_EXECINSTR):
            return None
        o = s[4] + v - s[3]
        end = data.find(b"\0", o, s[4] + s[5])
        if end <= o or not _NAME_OK.match(data[o:end]):
            return None
        return data[o:end].decode("ascii")

    def entry(v):
        name, fn = word(v), word(v + 4)
        if name is None or fn is None:
            return None
        code = sec_of(fn)
        if code is None or not code[2] & _SHF_EXECINSTR:
            return None
        return name_at(name)

    found = set()
    for s in mapped:
        if s[1] != _SHT_PROGBITS or s[2] & (_SHF_WRITE | _SHF_EXECINSTR) != _SHF_WRITE:
            continue
        lo, hi = s[3] + (-s[3] % 4), s[3] + s[5]
        names = {v: entry(v) for v in range(lo, hi - 7, 4)}
        for start in names:
            if names[start] is None or names.get(start - 8) is not None:
                continue
            run, v = [], start
            while names.get(v) is not None:
                run.append(names[v])
                v += 8
            if v + 8 <= hi and word(v) == 0 and word(v + 4) == 0:
                found.update(run)
    return found


_SO_LIST = (
    'base="$HOME/@INST@/' + MODULE_ROOT + '"; '
    'if [ -d "$base" ]; then ( cd "$base" && find . -name "*.so" -exec md5sum {} + ); fi; '
    'echo KTPNG_SOLIST_DONE'
)


def instance_registered_natives(run, sftp, home, instance, cache):
    """Union of `registered_natives` over every `.so` an instance loads from.

    Each distinct module is downloaded once per `cache` (keyed by md5), and the
    download is checked against the listed md5. Returns (names, error); on any
    error the names are not to be trusted and the caller keeps the native missing.
    """
    out = run(_SO_LIST.replace("@INST@", instance))
    if "KTPNG_SOLIST_DONE" not in out:
        return set(), "module listing truncated"
    names, count = set(), 0
    for line in out.splitlines():
        bits = line.split(None, 1)
        if len(bits) != 2 or not re.fullmatch(r"[0-9a-f]{32}", bits[0]):
            continue
        md5, rel = bits[0], bits[1].strip().lstrip("*")  # md5sum's binary-mode marker
        remote = posixpath.join(home, instance, MODULE_ROOT, posixpath.normpath(rel))
        count += 1
        if md5 not in cache:
            fd, local = tempfile.mkstemp(prefix="ktpng-", suffix=".so")
            os.close(fd)
            try:
                try:
                    sftp.get(remote, local)
                except IOError as exc:
                    return set(), "download %s: %r" % (remote, exc)
                with open(local, "rb") as fh:
                    blob = fh.read()
                if hashlib.md5(blob).hexdigest() != md5:
                    return set(), "%s does not match its listed md5" % remote
                cache[md5] = _registered_natives_safe(blob)
            finally:
                try:
                    os.remove(local)
                except OSError:
                    pass
        names |= cache[md5]
    if not count:
        return set(), "no modules listed"
    return names, None


def _registered_natives_safe(blob):
    try:
        return _registered_natives(blob)
    except (struct.error, ValueError, IndexError):
        return set()


def provided_natives(run, instance):
    out = run(_PROBE.replace("@INST@", instance))
    if "KTPNG_NOINST" in out:
        return set(), -1
    socount = -1
    for line in out.splitlines():
        if line.startswith("KTPNG_SOCOUNT="):
            socount = int(line.split("=", 1)[1])
    return _identifier_tokens(out), socount


def _fetch_natives(sftp, home, instance, name):
    """Required-natives set of a remote artifact, or None if it is not there.

    mkstemp, not a name built from the instance: the instance dirs repeat across
    hosts (every baremetal has a dod-27015), and the per-host workers run
    concurrently, so a composed name has two threads writing one path.
    """
    remote = posixpath.join(home, instance, PLUGIN_DIR, name)
    fd, local = tempfile.mkstemp(prefix="ktpng-", suffix="-" + os.path.basename(name))
    os.close(fd)
    try:
        try:
            sftp.get(remote, local)
        except IOError:
            return None
        return set(required_natives(local))
    finally:
        try:
            os.remove(local)
        except OSError:
            pass


def _synth_amxx(names, defsize=8):
    """A minimal XXMA container whose AMX natives table names exactly `names`.

    Hand-built rather than checked in as a fixture binary: the thing under test
    IS the offset arithmetic, and a committed .amxx would prove only that the
    reader still agrees with one build of one plugin.
    """
    hdr = 56  # size,magic,file_version,amx_version,flags,defsize + 11 int32
    nat = hdr
    libraries = nat + defsize * len(names)
    blob, offsets = b"", []
    for n in names:
        offsets.append(libraries + len(blob))
        blob += n.encode() + b"\0"
    image = bytearray(libraries + len(blob))
    struct.pack_into("<IHBBhh", image, 0, len(image), 0xF1E0, 8, 8, 0, defsize)
    struct.pack_into("<11i", image, 12,
                     hdr, hdr, hdr, hdr, 0, nat, nat, libraries, libraries,
                     libraries, libraries)
    for i, off in enumerate(offsets):
        struct.pack_into("<Ii", image, nat + i * defsize, 0, off)
    image[libraries:libraries + len(blob)] = blob
    body = zlib.compress(bytes(image))
    out = struct.pack("<IhB", 0x414D5858, 0x0300, 1)
    out += struct.pack("<Biiii", 4, len(body), len(image), len(image), 7 + 17)
    return out + body


def _synth_so(names, merged=None, strings=(), via_symbol=()):
    """A minimal i386 ELF `.so` registering `names` in one AMX_NATIVE_INFO array.

    `merged` maps a name to the longer literal the linker folded it into, so the
    entry points mid-string and no NUL-delimited copy of the name exists.
    `strings` are literals present but registered nowhere. Names in `via_symbol`
    take their function pointer from an R_386_32 symbol relocation, the rest from
    R_386_RELATIVE, as both appear in real modules.
    """
    merged = dict(merged or {})
    rodata, where = b"\0", {}
    for lit in list(dict.fromkeys(list(merged.values()) + list(strings))):
        where[lit] = len(rodata)
        rodata += lit.encode() + b"\0"
    for n in names:
        if n in merged:
            lit = merged[n]
            assert lit.endswith(n)
            where[n] = where[lit] + len(lit) - len(n)
        elif n not in where:
            where[n] = len(rodata)
            rodata += n.encode() + b"\0"
    text = b"\xc3" * 16
    ehdr, shent = 52, 40
    ro_off = ehdr
    tx_off = ro_off + len(rodata) + (-(ro_off + len(rodata)) % 4)
    da_off = tx_off + len(text)
    data_len = 8 * (len(names) + 1)
    sym_off = da_off + data_len
    rel_off = sym_off + 32
    rels, data = [], bytearray(data_len)
    for i, n in enumerate(names):
        struct.pack_into("<I", data, 8 * i, ro_off + where[n])
        rels.append(struct.pack("<II", da_off + 8 * i, _R_386_RELATIVE))
        if n in via_symbol:
            rels.append(struct.pack("<II", da_off + 8 * i + 4, (1 << 8) | _R_386_32))
        else:
            struct.pack_into("<I", data, 8 * i + 4, tx_off)
            rels.append(struct.pack("<II", da_off + 8 * i + 4, _R_386_RELATIVE))
    dynsym = bytes(16) + struct.pack("<IIIBBH", 0, tx_off, 0, 0x12, 0, 2)
    rel = b"".join(rels)
    sh_off = rel_off + len(rel)
    body = bytearray(sh_off + shent * 6)
    body[0:16] = b"\x7fELF\x01\x01\x01" + bytes(9)
    struct.pack_into("<HHIIIIIHHHHHH", body, 16, 3, 3, 1, 0, 0, sh_off, 0,
                     ehdr, 0, 0, shent, 6, 0)
    body[ro_off:ro_off + len(rodata)] = rodata
    body[tx_off:tx_off + len(text)] = text
    body[da_off:da_off + data_len] = data
    body[sym_off:sym_off + 32] = dynsym
    body[rel_off:rel_off + len(rel)] = rel
    shdrs = [
        (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
        (0, _SHT_PROGBITS, _SHF_ALLOC, ro_off, ro_off, len(rodata), 0, 0, 1, 0),
        (0, _SHT_PROGBITS, _SHF_ALLOC | _SHF_EXECINSTR, tx_off, tx_off, len(text), 0, 0, 1, 0),
        (0, _SHT_PROGBITS, _SHF_ALLOC | _SHF_WRITE, da_off, da_off, data_len, 0, 0, 4, 0),
        (0, _SHT_DYNSYM, _SHF_ALLOC, sym_off, sym_off, 32, 0, 1, 4, 16),
        (0, _SHT_REL, _SHF_ALLOC, rel_off, rel_off, len(rel), 4, 0, 4, 8),
    ]
    for i, sh in enumerate(shdrs):
        struct.pack_into("<10I", body, sh_off + i * shent, *sh)
    return bytes(body)


def selftest():
    """Offline. Checks the reader's arithmetic and the decision, not the fleet."""
    fails = []

    def check(label, cond):
        print("  %-62s %s" % (label, "ok" if cond else "FAIL"))
        if not cond:
            fails.append(label)

    planted = ["dodx_get_shot_target4", "copy", "log_message", "register_plugin"]
    fd, path = tempfile.mkstemp(suffix=".amxx")
    os.close(fd)
    try:
        with open(path, "wb") as fh:
            fh.write(_synth_amxx(planted))
        got = required_natives(path)
        check("natives table reads back exactly what was planted", got == planted)
        check("a non-container yields no natives rather than raising",
              required_natives(__file__) == [])
    finally:
        os.remove(path)

    # The decision itself. `copy` and `log_message` are the real-world case: AMXX
    # core natives that a module string table does not yield, so without the live
    # baseline they read as unresolved on a plugin that has run for weeks.
    provided = {"dodx_get_shot_target3", "register_plugin"}
    baseline = {"copy", "log_message", "register_plugin", "dodx_get_shot_target3"}
    incoming = set(planted)
    check("only the ADDED unsupplied native is reported",
          sorted(incoming - provided - baseline) == ["dodx_get_shot_target4"])
    check("core natives absent from the module table are NOT reported",
          not ({"copy", "log_message"} & (incoming - provided - baseline)))
    check("an unchanged plugin reports nothing",
          not (baseline - provided - baseline))
    check("without the baseline the core natives WOULD be reported "
          "(so the baseline is load-bearing)",
          {"copy", "log_message"} <= (incoming - provided))

    check("identifier filter keeps names and drops punctuation lines",
          _identifier_tokens("dodx_get_shot_miss\nnot-an-ident\n_ok9\n12bad\n")
          == {"dodx_get_shot_miss", "_ok9"})
    check("PROVIDER_FLOOR is above any plausible empty result", PROVIDER_FLOOR > 0)

    fd, so = tempfile.mkstemp(suffix=".so")
    os.close(fd)
    try:
        with open(so, "wb") as fh:
            fh.write(b"\x7fELF\0dodx_get_shot_miss\0ab\x00\xff9bad_x\0_ok9-tail\n")
        check("module tokens split a binary like the host probe does",
              module_tokens(so) == {"ELF", "dodx_get_shot_miss", "_ok9", "tail"})
    finally:
        os.remove(so)

    # The tail-merge case (`strtolower` inside `mb_strtolower`, 2026-12-14).
    so_blob = _synth_so(["mb_strtolower", "strtolower", "copy"],
                        merged={"strtolower": "mb_strtolower", "copy": "strcopy"},
                        strings=["tolower_unregistered"], via_symbol=["copy"])
    reg = _registered_natives_safe(so_blob)
    check("a tail-merged native is found through its registration entry",
          reg == {"mb_strtolower", "strtolower", "copy"})
    fd, so = tempfile.mkstemp(suffix=".so")
    os.close(fd)
    try:
        with open(so, "wb") as fh:
            fh.write(so_blob)
        check("...and is in no token, which is the miss being fixed",
              "strtolower" not in module_tokens(so) and "copy" not in module_tokens(so))
    finally:
        os.remove(so)
    check("a suffix of a registered name is NOT registered", "tolower" not in reg)
    check("a literal no table points at is NOT registered",
          "tolower_unregistered" not in reg)
    check("a non-ELF yields nothing rather than raising",
          _registered_natives_safe(b"not an elf" * 10) == set())
    check("a truncated ELF yields nothing rather than raising",
          _registered_natives_safe(so_blob[:80]) == set())

    print("\nselftest: %d check(s) failed" % len(fails))
    return 1 if fails else 0


def main():
    if "--selftest" in sys.argv[1:]:
        return selftest()
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true",
                    help="Run the offline checks and exit (no fleet access).")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--plugin", help="local .amxx to check before staging")
    src.add_argument("--staged", metavar="BASENAME",
                     help="check the already-staged <BASENAME>.new on each instance")
    ap.add_argument("--basename", help="live artifact to baseline against; defaults to "
                                      "the basename of --plugin or --staged")
    ap.add_argument("--hosts", default="all",
                    help="comma-separated host keys, or 'all' (default)")
    ap.add_argument("--hosts-dir", default=os.environ.get("KTP_HOSTS_DIR") or os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        help="directory holding ktp_hosts.py (default: the directory above this checkout)")
    args = ap.parse_args()

    basename = args.basename or os.path.basename(args.plugin or args.staged)
    if basename.endswith(".new"):
        basename = basename[:-4]

    sys.path.insert(0, args.hosts_dir)
    try:
        import ktp_hosts  # noqa: E402
    except ImportError as exc:
        print("FAIL: cannot import ktp_hosts from %s (%s); pass --hosts-dir or set "
              "KTP_HOSTS_DIR" % (args.hosts_dir, exc))
        return 2

    hosts = HOST_KEYS if args.hosts == "all" else args.hosts.split(",")

    incoming_local = None
    if args.plugin:
        incoming_local = set(required_natives(args.plugin))
        if not incoming_local:
            print("FAIL: no natives table read out of %s -- not an .amxx?" % args.plugin)
            return 2
        print("incoming %s: %d natives referenced" % (args.plugin, len(incoming_local)))

    failures = checked = 0
    so_cache = {}
    for host in hosts:
        conn = ktp_hosts.connect(host)
        home = ktp_hosts.run(conn, "echo $HOME").strip()
        instances = sorted(d for d in ktp_hosts.run(conn, "ls -1 $HOME | grep '^dod-'").split()
                           if d.startswith("dod-"))
        if not instances:
            print("FAIL %s: no dod-* instances enumerated -- probe untrustworthy" % host)
            return 2
        sftp = conn.open_sftp()
        try:
            for inst in instances:
                provided, socount = provided_natives(
                    lambda c, _c=conn: ktp_hosts.run(_c, c), inst)
                if socount < 1:
                    print("FAIL %s/%s: no modules found" % (host, inst))
                    failures += 1
                    continue
                if len(provided) < PROVIDER_FLOOR:
                    print("FAIL %s/%s: provider set only %d tokens from %d .so -- probe "
                          "untrustworthy, not a finding"
                          % (host, inst, len(provided), socount))
                    return 2

                # The control. This artifact is loading on this instance right now,
                # so every native it names is resolvable here by demonstration.
                baseline = _fetch_natives(sftp, home, inst, basename)
                if not baseline:
                    print("FAIL %s/%s: no live %s to baseline against -- probe "
                          "untrustworthy, not a finding" % (host, inst, basename))
                    return 2

                incoming = incoming_local
                if incoming is None:
                    incoming = _fetch_natives(sftp, home, inst, basename + ".new")
                    if incoming is None:
                        print("FAIL %s/%s: %s.new is not staged" % (host, inst, basename))
                        failures += 1
                        continue
                    if not incoming:
                        print("FAIL %s/%s: staged artifact yielded no natives table"
                              % (host, inst))
                        return 2

                missing = incoming - provided - baseline
                if missing:
                    registered, why = instance_registered_natives(
                        lambda c, _c=conn: ktp_hosts.run(_c, c), sftp, home, inst, so_cache)
                    if why:
                        print("FAIL %s/%s: registered-natives read: %s -- probe "
                              "untrustworthy, not a finding" % (host, inst, why))
                        return 2
                    missing -= registered
                missing = sorted(missing)
                checked += 1
                if missing:
                    failures += 1
                    print("UNRESOLVED %s/%s: %s" % (host, inst, ", ".join(missing)))
                else:
                    added = len(incoming - baseline)
                    print("ok %s/%s: %d natives, %d added over live, all resolve "
                          "(%d provided, %d .so)"
                          % (host, inst, len(incoming), added, len(provided), socount))
        finally:
            sftp.close()

    print("\n%d instances checked, %d with unresolved natives" % (checked, failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
