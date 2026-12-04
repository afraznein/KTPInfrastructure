"""ktp-backup-watchdog.sh: the storage-box leg and alert delivery.

The offsite leg asked shell-capable targets whether the newest dump was there, and
never asked the rsync-only storage box at all, so a dump that never reached it read
as offsite-safe. The alert post had no --fail, so a refused post printed "alert
sent". No network: rsync and curl are stubs on PATH.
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
while [ $# -gt 0 ]; do
  case "$1" in --files-from=*) cp "${1#--files-from=}" "$FAKE_DIR/files-from" ;; esac
  shift
done
[ -n "${FAKE_RSYNC_SLEEP:-}" ] && sleep "$FAKE_RSYNC_SLEEP"
printf '%b' "${FAKE_RSYNC_OUT:-}"
exit "${FAKE_RSYNC_RC:-0}"
"""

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
    })
    return {"env": env, "dir": tmp_path, "offsite": offsite}


def run(box, **env):
    e = dict(box["env"])
    e.update(env)
    return subprocess.run([BASH, str(SCRIPT)], capture_output=True, text=True, env=e, timeout=60)


def test_every_newest_dump_arrived_is_clean(box):
    r = run(box, FAKE_RSYNC_OUT="sending incremental file list\\n")
    assert r.returncode == 0, r.stdout + r.stderr
    asked = (box["dir"] / "files-from").read_text().split()
    assert sorted(asked) == sorted(DUMPS), "the storage box was not asked about the newest dumps"
    assert not (box["dir"] / "curl-called").exists()


def test_a_missing_config_archive_is_a_finding(box):
    (box["dir"] / "backups" / CONFIGS).unlink()
    r = run(box, FAKE_RSYNC_OUT="sending incremental file list\\n")
    assert r.returncode == 1
    assert "No config archive" in r.stdout


def test_a_stale_or_stub_config_archive_is_a_finding(box):
    archive = box["dir"] / "backups" / CONFIGS
    archive.write_bytes(b"x" * 20)
    old = time.time() - 9 * 86400
    os.utime(archive, (old, old))
    r = run(box, FAKE_RSYNC_OUT="sending incremental file list\\n")
    assert r.returncode == 1
    assert "Newest config archive is 216h old" in r.stdout
    assert "Newest config archive is only 20 bytes" in r.stdout


def test_an_offsite_config_naming_no_target_is_a_finding(box):
    box["offsite"].write_text("KTP_OFFSITE_HOST='typo'\n", encoding="utf-8", newline="\n")
    r = run(box)
    assert r.returncode == 1
    assert "names no targets" in r.stdout


def test_a_dump_missing_on_the_storage_box_is_a_finding(box):
    r = run(box, FAKE_RSYNC_OUT="<f+++++++++ %s\\n" % DUMPS[0])
    assert r.returncode == 1
    assert "Newest dump `%s` is missing or incomplete on `box.invalid`" % DUMPS[0] in r.stdout
    assert DUMPS[1] not in r.stdout
    assert "(alert sent)" in r.stdout


def test_directory_lines_are_not_findings(box):
    r = run(box, FAKE_RSYNC_OUT="cd+++++++++ ./\\n")
    assert r.returncode == 0, r.stdout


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
