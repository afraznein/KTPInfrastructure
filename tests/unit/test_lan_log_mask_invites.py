"""Invite tokens in the LAN site's nginx log: the vhost map that stops new ones, and the
one-off script that masks the ones already written."""
from __future__ import annotations

import gzip
import hashlib
import importlib.util
import os
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("lan_log_mask_invites",
                                              ROOT / "scripts" / "lan-log-mask-invites.py")
maskmod = importlib.util.module_from_spec(spec)
sys.modules["lan_log_mask_invites"] = maskmod
spec.loader.exec_module(maskmod)

DEPLOY = ROOT / "sites" / "lan-web" / "deploy"
TOKEN = "Zq3xT9vL0aB7mN2pR5sK8wY1FAKEFAKE"
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148 Safari/604.1"
MAP_LINE = '"~*(?s)^/invite/[^/]+(.*)$" "/invite/<redacted>$1";'


def line(path, method="GET", status=200, src="", ref="", hh="12"):
    return (f'2026-12-13T{hh}:00:00-05:00 198.51.100.7 "{method} {path}" {status} 512 '
            f'"{src}" "{ref}" "{UA}" "dodworldseries.com"\n').encode()


# Each pair is what nginx 1.24 wrote for one request before and after the map (both
# formats run side by side on a local nginx, 2026-12-14); the script must agree.
CASES = [
    (f"/invite/{TOKEN}", "/invite/<redacted>"),
    (f"/INVITE/{TOKEN}/extra", "/invite/<redacted>/extra"),
    ("/invite/", "/invite/"),
    ("/invite", "/invite"),
    ("/teams", "/teams"),
    (f"/x/invite/{TOKEN}", f"/x/invite/{TOKEN}"),
    ("/invite/a\\x0Ab/c", "/invite/<redacted>/c"),
    ("/invite/<redacted>", "/invite/<redacted>"),
    ("/invite/<redacted>/x", "/invite/<redacted>/x"),
]


@pytest.mark.parametrize("logged,masked", CASES)
def test_the_script_masks_exactly_what_the_nginx_map_now_writes(logged, masked):
    assert maskmod.mask_line(line(logged)) == line(masked)


def test_a_post_and_a_tagged_link_are_masked_and_nothing_else_moves():
    before = line(f"/invite/{TOKEN}", method="POST", status=303, src="discord",
                  ref="dodworldseries.com")
    after = maskmod.mask_line(before)
    assert TOKEN.encode() not in after
    assert after == before.replace(f"/invite/{TOKEN}".encode(), b"/invite/<redacted>")


def test_a_token_shaped_string_outside_the_request_path_is_left_alone():
    ua_line = line("/teams").replace(UA.encode(), b"curl /invite/abc")
    assert maskmod.mask_line(ua_line) == ua_line


def combined(path, ref="-"):
    return (f'198.51.100.7 - - [10/Dec/2026:12:00:00 -0500] "GET {path} HTTP/2.0" 200 512 '
            f'"{ref}" "{UA}"\n').encode()


def test_the_default_combined_log_is_masked_in_the_request_and_the_referrer():
    before = combined(f"/invite/{TOKEN}?src=discord", ref=f"https://dodworldseries.com/invite/{TOKEN}")
    after = maskmod.mask_line(before, "combined")
    assert after == combined("/invite/<redacted>?src=discord",
                             ref="https://dodworldseries.com/invite/<redacted>")
    assert maskmod.count([before], "combined") == (1, 1, 0)
    assert maskmod.count([after], "combined") == (1, 0, 1)
    for untouched in (combined("/teams", ref="https://dodworldseries.com/register"),
                      combined("/invite/"), combined("/invite/<redacted>")):
        assert maskmod.mask_line(untouched, "combined") == untouched


def test_a_token_only_in_the_combined_referrer_is_found(tmp_path, capsys):
    log = tmp_path / "access.log"
    log.write_bytes(combined("/teams", ref=f"https://dodworldseries.com/invite/{TOKEN}"))
    assert maskmod.main(["--format", "combined", "--log", str(log)]) == 1
    assert TOKEN not in capsys.readouterr().out


def test_the_example_and_the_live_patch_carry_the_same_map_and_format():
    example = (DEPLOY / "nginx-lan.conf.example").read_text(encoding="utf-8")
    patch = (DEPLOY / "nginx-lan-invite-mask.patch").read_text(encoding="utf-8")
    assert MAP_LINE in example and "+    " + MAP_LINE in patch
    fmt = '"$request_method $lanweb_log_uri"'
    assert fmt in example and fmt in patch
    assert '"$request_method $uri"' not in example
    # The traffic script reads this format; the path field must still parse.
    assert "\n-log_format lanweb_insights" in patch


def test_the_map_regex_agrees_with_the_script():
    # nginx is PCRE; Python's re reads this pattern the same way.
    rx = re.compile(r"(?si)^/invite/[^/]+(.*)$")
    for logged, masked in CASES:
        if logged.startswith("/invite/<redacted>") or "\\x" in logged:
            continue
        m = rx.match(logged)
        got = "/invite/<redacted>" + m.group(1) if m else logged
        assert got == masked, logged


def write_logs(tmp_path):
    base = tmp_path / "dodworldseries.access.log"
    base.write_bytes(line("/teams") + line(f"/invite/{TOKEN}"))
    one = pathlib.Path(str(base) + ".1")
    one.write_bytes(line(f"/invite/{TOKEN}") + line("/invite/<redacted>") + line("/rules")
                    + line(f"/invite/{TOKEN}", method="POST", status=303))
    gz = pathlib.Path(str(base) + ".2.gz")
    gz.write_bytes(gzip.compress(line(f"/invite/{TOKEN}/x") + line("/venue")))
    clean = pathlib.Path(str(base) + ".3.gz")
    clean.write_bytes(gzip.compress(line("/schedule")))
    for p in (base, one, gz, clean):
        os.chmod(p, 0o640)
    os.utime(one, (1_700_000_000, 1_700_000_000))
    return base, one, gz, clean


def test_a_dry_run_counts_and_changes_nothing(tmp_path, capsys):
    base, one, gz, clean = write_logs(tmp_path)
    before = {p: p.read_bytes() for p in (base, one, gz, clean)}
    assert maskmod.main(["--log", str(base), "--backup-dir", str(tmp_path / "b")]) == 1
    out = capsys.readouterr().out
    assert "token_lines=2" in out and "4 token line(s) found" in out
    assert TOKEN not in out and "198.51.100.7" not in out
    assert all(p.read_bytes() == b for p, b in before.items())


def test_apply_refuses_until_the_loaded_config_masks(tmp_path):
    base, *_ = write_logs(tmp_path)
    rc = maskmod.main(["--log", str(base), "--backup-dir", str(tmp_path), "--apply"],
                      reopen=lambda: None, masks=lambda: False)
    assert rc == 3
    assert TOKEN.encode() in base.read_bytes()


@pytest.mark.skipif(not hasattr(os, "chown"), reason="needs POSIX ownership calls")
def test_apply_backs_up_masks_keeps_mode_and_loses_no_line(tmp_path, capsys):
    base, one, gz, clean = write_logs(tmp_path)
    backups = tmp_path / "backups"
    backups.mkdir()
    originals = {p: p.read_bytes() for p in (base, one, gz)}
    clean_before = clean.read_bytes()
    nginx_fd = open(base, "ab")   # nginx's own handle on the live log

    def reopen():
        # Lines nginx wrote to the old file before the reopen landed, then the reopen.
        nginx_fd.write(line("/late-before-reopen"))
        nginx_fd.close()
        with open(base, "ab") as fh:
            fh.write(line("/invite/<redacted>", hh="13"))

    rc = maskmod.main(["--log", str(base), "--backup-dir", str(backups), "--apply"],
                      reopen=reopen, masks=lambda: True)
    out = capsys.readouterr().out
    assert rc == 0, out
    assert TOKEN not in out

    for p in (base, one, gz):
        data = maskmod.read_bytes(str(p))
        assert TOKEN.encode() not in data
        assert oct(os.stat(p).st_mode & 0o777) == "0o640"
        bak = list(backups.glob(p.name + ".bak-*-pre-invitemask"))
        assert len(bak) == 1 and bak[0].read_bytes() == originals[p]
    assert os.stat(one).st_mtime == 1_700_000_000
    assert clean.read_bytes() == clean_before          # nothing to mask: not touched
    assert not list(backups.glob(clean.name + "*"))

    assert maskmod.count(one.read_bytes().splitlines()) == (4, 0, 3)
    live = base.read_bytes()
    assert b"/late-before-reopen" in live and live.count(b"/invite/<redacted>") == 2
    assert maskmod.count(maskmod.read_bytes(str(gz)).splitlines()) == (2, 0, 1)
    assert hashlib.md5(maskmod.read_bytes(str(gz))).hexdigest() == hashlib.md5(
        maskmod.mask(gzip.decompress(originals[gz]))).hexdigest()


def test_no_log_is_could_not_look(tmp_path):
    assert maskmod.main(["--log", str(tmp_path / "absent.log")]) == 2
