"""ktp-backup-watchdog.sh: the storage-box leg and alert delivery.

The offsite leg asked shell-capable targets whether the newest dump was there, and
never asked the rsync-only storage box at all, so a dump that never reached it read
as offsite-safe. The alert post had no --fail, so a refused post printed "alert
sent". No network: rsync and curl are stubs on PATH.

The storage-box leg then compared with `rsync -ani`, whose itemize output also lists
attribute-only differences: the box holds the dumps at 644 against 600 here, so every
present dump came back as `.f...p.....` and was reported missing. It now lists the
remote directory and judges each newest dump by presence, size and mtime.
"""
import os
import pathlib
import shutil
import subprocess
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ktp-backup-watchdog.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None or shutil.which("timeout") is None,
                                reason="needs bash and coreutils timeout")

DUMPS = ["hlstatsx_20261129_030000.sql.gz", "hlstatsx_lan_20261129_030000.sql.gz",
         "ktp_lan_20261129_030000.sql.gz"]

CONFIGS = "configs_20261129_030000.tar.gz"

RSYNC = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$FAKE_DIR/rsync-args"
[ -n "${FAKE_RSYNC_SLEEP:-}" ] && sleep "$FAKE_RSYNC_SLEEP"
if [ "$1" = "-ani" ] && [ -n "${FAKE_RSYNC_ITEMIZE_FILE:-}" ]; then cat "$FAKE_RSYNC_ITEMIZE_FILE"
elif [ -n "${FAKE_RSYNC_FILE:-}" ]; then cat "$FAKE_RSYNC_FILE"; else printf '%b' "${FAKE_RSYNC_OUT:-}"; fi
exit "${FAKE_RSYNC_RC:-0}"
"""

FIXTURE = ROOT / "tests" / "fixtures" / "backup_watchdog"

CURL = """#!/usr/bin/env bash
touch "$FAKE_DIR/curl-called"
exit "${FAKE_CURL_RC:-0}"
"""


@pytest.fixture
def box(tmp_path):
    backups = tmp_path / "backups"
    backups.mkdir()
    # An older dump beside each newest one, so "newest" has to be chosen.
    old = time.time() - 9 * 86400
    for name in DUMPS:
        older = backups / name.replace("20261129", "20261122")
        older.write_bytes(b"x" * 4096)
        os.utime(older, (old, old))
        (backups / name).write_bytes(b"x" * 4096)
    (backups / CONFIGS).write_bytes(b"x" * 4096)
    hb = tmp_path / "lastrun"
    hb.write_text("", encoding="utf-8")
    offsite = tmp_path / "offsite.conf"
    offsite.write_text("KTP_OFFSITE_HOSTS=''\nKTP_OFFSITE_RSYNC_HOSTS='u@box.invalid'\n"
                       "KTP_OFFSITE_RSYNC_RSH='ssh -p 23'\nKTP_OFFSITE_RSYNC_DB_DIR=/dumps\n",
                       encoding="utf-8", newline="\n")
    relay = tmp_path / "relay.conf"
    relay.write_text("RELAY_URL=http://relay.invalid\nAUTH_SECRET=x\nPERF_ALERT_CHANNEL=1\n",
                     encoding="utf-8", newline="\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("rsync", RSYNC), ("curl", CURL)):
        f = bindir / name
        f.write_text(body, encoding="utf-8", newline="\n")
        f.chmod(0o755)
    env = dict(os.environ)
    env.update({
        "PATH": "%s%s%s" % (bindir, os.pathsep, os.environ["PATH"]),
        "FAKE_DIR": str(tmp_path),
        "KTP_BACKUP_HEARTBEAT": str(hb), "KTP_BACKUP_DIR": str(backups),
        "KTP_OFFSITE_CONF": str(offsite), "KTP_BACKUP_RELAY_CONF": str(relay),
        # The listing's times are client-local; pin the zone so they mean one thing.
        "TZ": "UTC",
    })
    return {"env": env, "dir": tmp_path, "offsite": offsite}


def listing(box, override=None):
    """An `rsync --list-only` of the box, built from the local dumps (same size, same mtime)."""
    override = override or {}
    lines = ["drwxrwxr-x             79 2026/12/06 04:05:01 ."]
    for f in sorted((box["dir"] / "backups").iterdir()):
        st = f.stat()
        size, mtime = override.get(f.name, (st.st_size, st.st_mtime))
        if size is None:
            continue
        stamp = time.strftime("%Y/%m/%d %H:%M:%S", time.gmtime(mtime))
        lines.append("-rw-r--r-- %14s %s %s" % ("{:,}".format(size), stamp, f.name))
    return "\n".join(lines) + "\n"


def run(box, **env):
    e = dict(box["env"])
    e.update(env)
    return subprocess.run([BASH, str(SCRIPT)], capture_output=True, text=True, env=e, timeout=60)


def test_every_newest_dump_arrived_is_clean(box):
    r = run(box, FAKE_RSYNC_OUT=listing(box))
    assert r.returncode == 0, r.stdout + r.stderr
    args = (box["dir"] / "rsync-args").read_text().split("\n")
    assert "--list-only" in args and "u@box.invalid:/dumps/" in args
    assert not (box["dir"] / "curl-called").exists()


def test_a_missing_config_archive_is_a_finding(box):
    (box["dir"] / "backups" / CONFIGS).unlink()
    r = run(box, FAKE_RSYNC_OUT=listing(box))
    assert r.returncode == 1
    assert "No config archive" in r.stdout


def test_a_stale_or_stub_config_archive_is_a_finding(box):
    archive = box["dir"] / "backups" / CONFIGS
    archive.write_bytes(b"x" * 20)
    old = time.time() - 9 * 86400
    os.utime(archive, (old, old))
    r = run(box, FAKE_RSYNC_OUT=listing(box))
    assert r.returncode == 1
    assert "Newest config archive is 216h old" in r.stdout
    assert "Newest config archive is only 20 bytes" in r.stdout


def test_an_offsite_config_naming_no_target_is_a_finding(box):
    box["offsite"].write_text("KTP_OFFSITE_HOST='typo'\n", encoding="utf-8", newline="\n")
    r = run(box)
    assert r.returncode == 1
    assert "names no targets" in r.stdout


def test_a_dump_missing_on_the_storage_box_is_a_finding(box):
    # Last week's generation of the same database is listed; it must not stand in.
    r = run(box, FAKE_RSYNC_OUT=listing(box, {DUMPS[0]: (None, 0)}))
    assert r.returncode == 1
    assert "Newest dump `%s` is NOT on `box.invalid`" % DUMPS[0] in r.stdout
    assert DUMPS[1] not in r.stdout
    assert "(alert sent)" in r.stdout


def test_a_short_copy_on_the_storage_box_is_a_finding(box):
    mtime = (box["dir"] / "backups" / DUMPS[1]).stat().st_mtime
    r = run(box, FAKE_RSYNC_OUT=listing(box, {DUMPS[1]: (1024, mtime)}))
    assert r.returncode == 1
    assert "`%s` on `box.invalid` is 1024 bytes, here 4096" % DUMPS[1] in r.stdout
    assert DUMPS[0] not in r.stdout


def test_a_same_size_copy_with_another_mtime_is_a_finding(box):
    mtime = (box["dir"] / "backups" / DUMPS[2]).stat().st_mtime
    r = run(box, FAKE_RSYNC_OUT=listing(box, {DUMPS[2]: (4096, mtime - 7 * 86400)}))
    assert r.returncode == 1
    assert "`%s` on `box.invalid` has mtime" % DUMPS[2] in r.stdout
    assert "not the copy taken here" in r.stdout


def test_a_one_second_mtime_skew_is_tolerated(box):
    mtime = (box["dir"] / "backups" / DUMPS[2]).stat().st_mtime
    r = run(box, FAKE_RSYNC_OUT=listing(box, {DUMPS[2]: (4096, mtime + 1)}))
    assert r.returncode == 0, r.stdout


def test_directory_lines_are_not_findings(box):
    r = run(box, FAKE_RSYNC_OUT="drwxrwxr-x 79 2026/12/06 04:05:01 .\n" + listing(box).split("\n", 1)[1])
    assert r.returncode == 0, r.stdout


def test_real_storage_box_listing_with_only_permissions_differing_is_clean(box):
    """Captured 2026-12-11 from the storage box (account id removed): the dumps the watchdog
    reported missing that morning, listed at 644 against 600 here, same size, same second.
    The stub answers an itemize dry run with that morning's real perms-only lines, so the old
    comparison fails this test and the new one must not."""
    backups = box["dir"] / "backups"
    for f in list(backups.iterdir()):
        f.unlink()
    real = {"hlstatsx_20261206_030001.sql.gz": (2015175193, 1796544558),
            "hlstatsx_lan_20261206_030001.sql.gz": (33398410, 1796544570),
            "ktp_lan_20261206_030001.sql.gz": (147461, 1796544571)}
    try:
        for name, (size, mtime) in real.items():
            f = backups / name
            with open(f, "wb") as fh:
                fh.truncate(size)  # sparse where the filesystem allows; only the size is read
            f.chmod(0o600)
            os.utime(f, (mtime, mtime))
        (backups / CONFIGS).write_bytes(b"x" * 4096)
        r = run(box, FAKE_RSYNC_FILE=str(FIXTURE / "storagebox_list_20261211.txt"),
                FAKE_RSYNC_ITEMIZE_FILE=str(FIXTURE / "storagebox_itemize_20261211.txt"),
                TZ="EST5", KTP_BACKUP_MAX_AGE_HOURS="1000000")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "OK" in r.stdout
        # Control: the same capture against a local dump one byte longer must fail.
        with open(backups / "ktp_lan_20261206_030001.sql.gz", "r+b") as fh:
            fh.truncate(147462)
        os.utime(backups / "ktp_lan_20261206_030001.sql.gz", (1796544571, 1796544571))
        r = run(box, FAKE_RSYNC_FILE=str(FIXTURE / "storagebox_list_20261211.txt"),
                TZ="EST5", KTP_BACKUP_MAX_AGE_HOURS="1000000")
        assert r.returncode == 1
        assert "is 147461 bytes, here 147462" in r.stdout
    finally:
        for f in list(backups.iterdir()):
            f.unlink()


def test_an_unreachable_storage_box_is_not_read_as_safe(box):
    r = run(box, FAKE_RSYNC_RC="255")
    assert r.returncode == 1
    assert "did not answer (rsync exit 255)" in r.stdout


def test_a_hung_storage_box_is_bounded(box):
    start = time.monotonic()
    r = run(box, FAKE_RSYNC_SLEEP="30", KTP_OFFSITE_CHECK_TIMEOUT="1")
    assert time.monotonic() - start < 20
    assert r.returncode == 1
    assert "did not answer (rsync exit 124)" in r.stdout


def test_missing_transport_config_is_said_not_skipped(box):
    box["offsite"].write_text("KTP_OFFSITE_HOSTS=''\nKTP_OFFSITE_RSYNC_HOSTS='u@box.invalid'\n",
                              encoding="utf-8", newline="\n")
    r = run(box)
    assert r.returncode == 1
    assert "were NOT checked" in r.stdout


def test_a_refused_alert_is_not_reported_as_sent(box):
    r = run(box, FAKE_RSYNC_RC="255", FAKE_CURL_RC="22")
    assert r.returncode == 1
    assert "(alert NOT delivered" in r.stdout
    assert "(alert sent)" not in r.stdout


def test_alert_post_is_bounded_and_fails_on_http_errors():
    code = SCRIPT.read_text(encoding="utf-8")
    post = code[code.index("curl -sS"):].split("\n", 1)[0]
    assert "--fail" in post and "--max-time" in post
