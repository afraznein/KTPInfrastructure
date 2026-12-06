"""A lan-web deploy ships tools/, migrations/ and migrate.py beside app/, and the
drift check looks at exactly what the deploy ships.

They were neither shipped nor checked, so the reset tool on the box could be a
release behind the app it resets with nothing to say so. The property held
here is one list read two ways: what rsync sends, and what the pre-flight
inspects before --delete runs.
"""
from __future__ import annotations

import errno
import importlib.util
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "provision" / "deploy-lan-web.sh"
EXCLUDES = ROOT / "provision" / "lan-web-sync.exclude"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
needs_bash = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")


def _load():
    spec = importlib.util.spec_from_file_location(
        "ktp_lan_web_drift_targets", ROOT / "scripts" / "ktp-lan-web-drift.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ktp_lan_web_drift_targets"] = mod
    spec.loader.exec_module(mod)
    return mod


drift = _load()


@pytest.fixture()
def excludes():
    return drift.load_excludes(str(EXCLUDES))


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    text = DEPLOY.read_text(encoding="utf-8")
    assert begin in text and end in text, "%s markers are gone from the shipped script" % name
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


class FakeSFTP:
    """Just enough of paramiko's SFTP client, over a local directory."""

    def __init__(self, root, unreadable=()):
        self.root, self.unreadable = pathlib.Path(root), set(unreadable)

    def _local(self, path):
        return self.root / path.lstrip("/")

    def listdir_attr(self, path):
        if path in self.unreadable:
            raise OSError(errno.EACCES, "Permission denied")
        local = self._local(path)
        if not local.is_dir():
            raise OSError(errno.ENOENT, "No such file")
        out = []
        for child in sorted(local.iterdir()):
            entry = type("Attr", (), {})()
            entry.filename, entry.st_mode = child.name, child.lstat().st_mode
            out.append(entry)
        return out

    def stat(self, path):
        if not self._local(path).exists():
            raise OSError(errno.ENOENT, "No such file")
        return self._local(path).stat()

    def open(self, path, mode="rb"):
        return open(self._local(path), "rb")

    def readlink(self, path):
        return os.readlink(self._local(path))


def tree(home, files):
    for rel, text in files.items():
        path = pathlib.Path(home) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


RELEASE = {"app/main.py": "app\n", "app/routes/public.py": "routes\n",
           "tools/reset_for_event.py": "reset\n", "migrations/0001_init.sql": "create\n",
           "migrate.py": "migrate\n"}


def check(tmp_path, excludes, box_files, repo_files=RELEASE, **kw):
    src, box = tmp_path / "src", tmp_path / "box"
    tree(src, repo_files)
    tree(box / "opt" / "lan-web", box_files)
    repo = drift.local_targets(str(src), *excludes)
    held, absent = drift.remote_targets(FakeSFTP(box, **kw), "/opt/lan-web", *excludes)
    lines, code = drift.verdict(repo, held, absent)
    return "\n".join(lines), code, absent


# ── one list, two readers ────────────────────────────────────────────────
def test_the_drift_check_looks_at_exactly_what_the_deploy_ships():
    text = block("lan-web-sync-targets")
    dirs = re.search(r"^SYNC_DIRS=\(([^)]*)\)", text, re.M).group(1).split()
    files = re.search(r"^SYNC_FILES=\(([^)]*)\)", text, re.M).group(1).split()
    assert [n for n, kind in drift.TARGETS if kind == "dir"] == dirs
    assert [n for n, kind in drift.TARGETS if kind == "file"] == files


def test_tools_migrations_and_migrate_py_ship_beside_the_app():
    assert dict(drift.TARGETS) == {"app": "dir", "tools": "dir", "migrations": "dir",
                                   "migrate.py": "file"}


# ── the drift check sees the new paths ───────────────────────────────────
def test_a_box_that_matches_is_in_sync(tmp_path, excludes):
    report, code, absent = check(tmp_path, excludes, RELEASE)
    assert code == drift.EXIT_SYNC and "in sync" in report and absent == []


@pytest.mark.parametrize("stray", ["tools/hotfix_seed.py", "migrations/0099_by_hand.sql",
                                   "tools/sub/notes.txt"])
def test_a_box_only_file_in_a_shipped_directory_is_the_box_only_refusal(tmp_path, excludes, stray):
    report, code, _ = check(tmp_path, excludes, {**RELEASE, stray: "only here\n"})
    assert code == drift.EXIT_BOX_ONLY
    assert re.search(r"^BOX-ONLY", report, re.M) and "   + %s" % stray in report


@pytest.mark.parametrize("path", ["tools/reset_for_event.py", "migrations/0001_init.sql", "migrate.py"])
def test_a_stale_copy_beside_the_app_is_drift(tmp_path, excludes, path):
    report, code, _ = check(tmp_path, excludes, {**RELEASE, path: "an older release\n"})
    assert code == drift.EXIT_DRIFT and "   ! %s" % path in report
    assert "BOX-ONLY" not in report


def test_a_migration_the_box_never_received_is_repo_only(tmp_path, excludes):
    report, code, _ = check(tmp_path, excludes, RELEASE,
                            repo_files={**RELEASE, "migrations/0002_more.sql": "alter\n"})
    assert code == drift.EXIT_DRIFT and "   - migrations/0002_more.sql" in report


def test_a_directory_never_shipped_reads_as_repo_only_and_is_named(tmp_path, excludes):
    box = {k: v for k, v in RELEASE.items() if k.startswith("app/")}
    report, code, absent = check(tmp_path, excludes, box)
    assert sorted(absent) == ["migrate.py", "migrations", "tools"]
    assert code == drift.EXIT_DRIFT
    assert "not on the box yet: tools" in report and "   - tools/reset_for_event.py" in report
    assert "   - migrate.py" in report


def test_a_directory_that_cannot_be_read_is_a_failure_not_an_empty_one(tmp_path, excludes):
    with pytest.raises(OSError) as exc:
        check(tmp_path, excludes, RELEASE, unreadable={"/opt/lan-web/tools"})
    assert exc.value.errno == errno.EACCES


def test_the_same_exclude_list_applies_in_the_new_directories(tmp_path, excludes):
    box = {**RELEASE, "tools/__pycache__/reset_for_event.cpython-312.pyc": "x",
           "tools/.deploy-bak-20260101/old.py": "x", "migrations/venv/x.py": "x"}
    report, code, _ = check(tmp_path, excludes, box)
    assert code == drift.EXIT_SYNC, report


def test_a_bak_fossil_in_tools_is_visible(tmp_path, excludes):
    report, code, _ = check(tmp_path, excludes,
                            {**RELEASE, "tools/reset_for_event.py.bak-20261130": "x\n"})
    assert code == drift.EXIT_BOX_ONLY and "reset_for_event.py.bak-20261130" in report


def test_what_sits_beside_the_shipped_paths_is_not_the_checks_business(tmp_path, excludes):
    """data/ holds uploads and venv/ the interpreter; neither is synced, so
    neither may read as box-only and refuse every deploy."""
    box = {**RELEASE, "data/photos/1.jpg": "x", "venv/bin/python": "x", ".env": "SECRET=1\n"}
    report, code, _ = check(tmp_path, excludes, box)
    assert code == drift.EXIT_SYNC, report


def test_the_app_is_the_only_path_a_serving_box_must_already_hold():
    assert drift.REQUIRED_ON_BOX == ("app",)


def test_the_old_app_only_settings_refuse_instead_of_checking_less(monkeypatch, capsys):
    monkeypatch.setenv("LAN_WEB_REMOTE", "/opt/lan-web/app")
    assert drift.main() == drift.EXIT_FAILED
    assert "LAN_WEB_REMOTE_HOME" in capsys.readouterr().err


# ── the deploy script ────────────────────────────────────────────────────
def run_sync(extra="", dirs="app tools migrations"):
    script = ("set -euo pipefail\n"
              'EXCLUDES=/x/lan-web-sync.exclude; SRC_HOME=/src; USER=root; HOST=box; DST_HOME=/opt/lan-web\n'
              "FLEET_RSH='ssh -o StrictHostKeyChecking=yes'\n"
              "SYNC_DIRS=(%s); SYNC_FILES=(migrate.py)\n" % dirs
              + 'rsync() { echo "RSYNC $*"; }\n'
              + block("lan-web-sync-all")
              + "sync_all %s\n" % extra)
    p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return [line[len("RSYNC "):] for line in p.stdout.splitlines() if line.startswith("RSYNC ")]


@needs_bash
def test_each_shipped_directory_is_synced_into_its_own_directory_on_the_box():
    calls = run_sync()
    for name in ("app", "tools", "migrations"):
        [call] = [c for c in calls if c.endswith("/src/%s/ root@box:/opt/lan-web/%s/" % (name, name))]
        assert "--delete" in call and "--exclude-from /x/lan-web-sync.exclude" in call
    assert len(calls) == 4


@needs_bash
def test_delete_never_reaches_the_directory_that_holds_uploads_and_the_venv():
    for call in run_sync():
        assert not call.rstrip("/").endswith("root@box:/opt/lan-web"), call
        if "--delete" in call:
            assert re.search(r"root@box:/opt/lan-web/(app|tools|migrations)/$", call), call


@needs_bash
def test_every_rsync_goes_through_the_pinned_ssh_command():
    calls = run_sync()
    assert calls and all(c.startswith("-e ssh -o StrictHostKeyChecking=yes ") for c in calls), calls


def test_the_pinned_ssh_command_is_built_from_the_fleet_known_hosts():
    src = DEPLOY.read_text(encoding="utf-8")
    assert 'KNOWN_HOSTS_FLEET="$REPO_ROOT/config/known_hosts.fleet"' in src
    assert src.index("FLEET_RSH=") < src.index("# >>> lan-web-sync-all")
    assert not re.search(r'^\s*(HEALTH="\$\()?ssh "\$USER@', src, re.M), "an ssh without SSH_OPTS"


@needs_bash
def test_migrate_py_is_copied_as_one_file_without_delete():
    [call] = [c for c in run_sync() if c.endswith("root@box:/opt/lan-web/migrate.py")]
    assert "/src/migrate.py" in call and "--delete" not in call


@needs_bash
def test_a_dry_run_passes_dry_run_to_every_rsync():
    assert all("--dry-run" in c for c in run_sync("--dry-run"))


@needs_bash
def test_migrations_only_ships_no_app_and_no_tools():
    calls = run_sync(dirs="migrations")
    assert len(calls) == 2 and not any("/app/" in c or "/tools/" in c for c in calls)


def test_the_pending_migration_refusal_is_kept_for_a_full_deploy():
    src = DEPLOY.read_text(encoding="utf-8")
    assert "ktp-lan-web-migrations.py" in src and "--allow-pending-migrations" in src
    gate = re.search(r'if \[ "\$MIG_RC" -ne 0 \] && \[ "\$APPLY" -eq 1 \] && '
                     r'\[ "\$ALLOW_PENDING" -ne 1 \] && \[ "\$MIG_ONLY" -ne 1 \]; then', src)
    assert gate, "the pending-migration gate changed shape"
    assert "REFUSING: the box has not recorded the migrations" in src[gate.end():gate.end() + 400]


def test_the_gates_sit_before_anything_is_synced():
    src = DEPLOY.read_text(encoding="utf-8")
    assert src.index("== pre-flight: drift check ==") < src.index("== pre-flight: migrations ==") \
        < src.index('echo "== deploy =="')
    assert src.index("# >>> lan-web-untracked-gate") < src.index('echo "== deploy =="')


def test_migrations_only_never_restarts_the_service():
    src = DEPLOY.read_text(encoding="utf-8")
    assert src.index('if [ "$MIG_ONLY" -eq 1 ]; then\n  echo\n  echo "migrations shipped') \
        < src.index('echo "== restart =="')
