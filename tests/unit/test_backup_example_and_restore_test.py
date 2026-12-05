"""ktp-backup.sh.example runs as written and satisfies its watchdog; the restore
test refuses a dump that would write to a live database.

The example put --defaults-extra-file after another option (mysqldump refuses
that), dumped one database of the three the watchdog checks, and never touched
the heartbeat. The restore test piped any dump into `mysql <scratch>`, so a dump
carrying USE would have restored over the live database. mysqldump and mysql are
stubs on PATH.
"""
import gzip
import os
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKUP = ROOT / "scripts" / "ktp-backup.sh.example"
RESTORE = ROOT / "scripts" / "ktp-restore-test.sh"
WATCHDOG = ROOT / "scripts" / "ktp-backup-watchdog.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")

MYSQLDUMP = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_DIR/mysqldump-calls"
case "$1" in --defaults-extra-file=*) ;; *) echo "unknown variable defaults-extra-file" >&2; exit 7 ;; esac
db="${@: -1}"
[ "$db" = "${FAIL_DB:-}" ] && exit 2
head -c 4096 /dev/urandom | base64
"""

MYSQL = """#!/usr/bin/env bash
args="$*"
printf '%s\\n' "$args" >> "$FAKE_DIR/mysql-calls"
case "$args" in
  *schema_name=*) echo 1 ;;
  *information_schema.tables*) echo t1 ;;
  *"COUNT(*)"*) echo 5 ;;
  *-e*) ;;
  *) cat > "$FAKE_DIR/restored" ;;
esac
"""


def stub(bindir, name, body):
    f = bindir / name
    f.write_text(body, encoding="utf-8", newline="\n")
    f.chmod(0o755)


@pytest.fixture
def box(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub(bindir, "mysqldump", MYSQLDUMP)
    stub(bindir, "mysql", MYSQL)
    cnf = tmp_path / "my.cnf"
    cnf.write_text("[client]\n", encoding="utf-8")
    backups = tmp_path / "backups"
    backups.mkdir()
    conf = tmp_path / "conf"
    conf.mkdir()
    (conf / "a.conf").write_text("x\n", encoding="utf-8")
    env = dict(os.environ)
    env.update({
        "KTP_BACKUP_CONFIG_SOURCES": str(conf / "*.conf"),
        "PATH": "%s%s%s" % (bindir, os.pathsep, os.environ["PATH"]),
        "FAKE_DIR": str(tmp_path),
        "KTP_BACKUP_DIR": str(backups),
        "KTP_BACKUP_HEARTBEAT": str(tmp_path / "state" / "lastrun"),
        "KTP_BACKUP_MYSQL_CNF": str(cnf),
    })
    return {"env": env, "dir": tmp_path, "backups": backups}


def run(box, script, *args, **env):
    e = dict(box["env"])
    e.update(env)
    return subprocess.run([BASH, str(script), *args], capture_output=True, text=True,
                          env=e, timeout=60)


def watchdog_databases():
    for line in WATCHDOG.read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASES="):
            return line.split("=", 1)[1].strip('"').split()
    raise AssertionError("watchdog DATABASES not found")


def test_backup_dumps_every_watched_database_and_touches_the_heartbeat(box):
    r = run(box, BACKUP)
    assert r.returncode == 0, r.stdout + r.stderr
    for db in watchdog_databases():
        assert list(box["backups"].glob("%s_[0-9]*.sql.gz" % db)), db
    assert (box["dir"] / "state" / "lastrun").exists()
    calls = (box["dir"] / "mysqldump-calls").read_text(encoding="utf-8").splitlines()
    assert len(calls) == len(watchdog_databases())
    for c in calls:
        assert c.startswith("--defaults-extra-file=")
        assert "--single-transaction" in c
        assert "--databases" not in c and "--all-databases" not in c


def test_a_failed_dump_prunes_nothing_and_leaves_the_heartbeat(box):
    old = box["backups"] / "hlstatsx_20200101_030000.sql.gz"
    old.write_bytes(b"x" * 2048)
    os.utime(old, (0, 0))
    r = run(box, BACKUP, FAIL_DB="hlstatsx_lan")
    assert r.returncode == 2
    assert old.exists()
    assert not (box["dir"] / "state" / "lastrun").exists()
    assert [p.name for p in box["backups"].glob("*.sql.gz")] == [old.name]


def test_backup_archives_configs_and_writes_owner_only_files(box):
    r = run(box, BACKUP)
    assert r.returncode == 0, r.stdout + r.stderr
    archives = list(box["backups"].glob("configs_[0-9]*.tar.gz"))
    assert len(archives) == 1
    for f in list(box["backups"].iterdir()):
        assert f.stat().st_mode & 0o077 == 0, "%s is readable beyond its owner" % f.name


def test_a_failed_config_archive_fails_the_run(box):
    old = box["backups"] / "hlstatsx_20200101_030000.sql.gz"
    old.write_bytes(b"x" * 2048)
    os.utime(old, (0, 0))
    r = run(box, BACKUP, KTP_BACKUP_CONFIG_SOURCES=str(box["dir"] / "conf" / "missing.conf"))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "config archive FAILED" in r.stdout
    assert old.exists(), "a failed archive must not reach the prune"
    assert not (box["dir"] / "state" / "lastrun").exists()
    assert not list(box["backups"].glob("configs_*.tar.gz"))
    assert len(list(box["backups"].glob("*_[0-9]*.sql.gz"))) == 4, "the good dumps are kept"


def write_dump(box, text):
    p = box["backups"] / "hlstatsx_20261129_030000.sql.gz"
    with gzip.open(p, "wt", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


PLAIN = "-- MySQL dump\nCREATE TABLE `t1` (id int);\nINSERT INTO `t1` VALUES (1);\n"


@pytest.mark.parametrize("bad", [
    "USE `hlstatsx`;\n",
    "CREATE DATABASE /*!32312 IF NOT EXISTS*/ `hlstatsx`;\n",
])
def test_restore_refuses_a_dump_that_switches_database(box, bad):
    write_dump(box, "-- MySQL dump\n" + bad + PLAIN + ("INSERT INTO `t1` VALUES (2);\n" * 5000))
    r = run(box, RESTORE, "hlstatsx")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "REFUSED" in r.stderr
    calls = (box["dir"] / "mysql-calls").read_text(encoding="utf-8")
    assert "CREATE DATABASE" not in calls
    assert not (box["dir"] / "restored").exists()


def test_restore_refuses_a_switch_past_the_head(box):
    write_dump(box, PLAIN + ("INSERT INTO `t1` VALUES (2);\n" * 5000) + "USE `other`;\n")
    assert run(box, RESTORE, "hlstatsx").returncode == 3


def test_restore_runs_a_plain_dump(box):
    write_dump(box, PLAIN)
    r = run(box, RESTORE, "hlstatsx")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (box["dir"] / "restored").read_text(encoding="utf-8") == PLAIN


def test_restore_without_a_dump_could_not_look(box):
    assert run(box, RESTORE, "hlstatsx").returncode == 2
