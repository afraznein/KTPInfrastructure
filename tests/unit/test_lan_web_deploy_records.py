"""A lan-web deploy records what it shipped, and never fails because it could not.

The recording block is cut out of the shipped script by marker and run against a scratch
repo, a scratch box and the real ktp-install, with ssh replaced by a local shell.
"""
from __future__ import annotations

import hashlib
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "provision" / "deploy-lan-web.sh"
KTP_INSTALL = ROOT / "scripts" / "ktp-install"
HEADER = "\t".join(["installed_path", "md5", "source_repo", "source_commit", "source_path",
                    "deployed_at_iso", "previous_md5", "deployed_by"])
RELS = "sites/lan-web/app sites/lan-web/tools sites/lan-web/migrations sites/lan-web/migrate.py"
FILES = {"app/main.py": "app\n", "app/routes/public.py": "routes\n", "app/static/a b's.css": "css\n",
         "tools/reset.py": "reset\n", "migrations/0001_init.sql": "create\n", "migrate.py": "migrate\n"}

pytestmark = pytest.mark.skipif(sys.platform == "win32" or shutil.which("git") is None,
                                reason="ktp-install needs POSIX")


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    text = DEPLOY.read_text(encoding="utf-8")
    assert begin in text and end in text, "%s markers are gone from the shipped script" % name
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def md5(text):
    return hashlib.md5(text.encode()).hexdigest()


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def write(home, files):
    for rel, text in files.items():
        path = home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@pytest.fixture
def env(tmp_path):
    """A repo and a box that a deploy has just made equal."""
    repo, box = tmp_path / "repo", tmp_path / "box"
    (repo / "scripts").mkdir(parents=True)
    (repo / "provision").mkdir()
    for name in ("ktp-lan-web-record.py", "ktp-lan-web-drift.py", "ktp_hostkeys.py"):
        shutil.copy(ROOT / "scripts" / name, repo / "scripts")
    shutil.copy(ROOT / "provision" / "lan-web-sync.exclude", repo / "provision")
    write(repo / "sites" / "lan-web", FILES)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "one")
    write(box, FILES)
    return {"repo": repo, "box": box, "manifest": tmp_path / "DEPLOYED.tsv", "tool": KTP_INSTALL, "tmp": tmp_path}


def commit(env, change, drop=()):
    home = env["repo"] / "sites" / "lan-web"
    write(home, change)
    for rel in drop:
        (home / rel).unlink()
    git(env["repo"], "add", "-A")
    git(env["repo"], "commit", "-q", "-m", "next")


def deploy_record(env, force_src=0, ssh='bash -c "${@: -1}"', rels=RELS, extra=""):
    script = ("set -euo pipefail\n"
              "SSH_OPTS=(-o X=y); USER=root; HOST=box; FORCE_SRC=%d\n"
              "REPO_ROOT='%s'; DST_HOME='%s'; SRC_RELS=(%s)\n"
              'SOURCE_COMMIT="$(git -C "$REPO_ROOT" rev-parse HEAD)"\n'
              "ssh() { %s; }\n" % (force_src, env["repo"], env["box"], rels, ssh)
              + extra + block("lan-web-record") + "record_deploy\necho DEPLOY_WENT_ON\n")
    tool = env["tmp"] / "ktp-install"
    if not tool.exists():
        shutil.copy(env["tool"], tool)
        tool.chmod(0o755)
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, KTP_INSTALL=str(tool), KTP_MANIFEST=str(env["manifest"]),
                                KTP_DEPLOYED_BY="t@t"))
    assert p.returncode == 0 and p.stdout.endswith("DEPLOY_WENT_ON\n"), p.stdout + p.stderr
    return p


def rows(env):
    if not env["manifest"].exists():
        return []
    lines = env["manifest"].read_text().splitlines()
    assert lines[0] == HEADER
    return [line.split("\t") for line in lines[1:]]


def report(env):
    return subprocess.run([sys.executable, str(KTP_INSTALL), "--report"], capture_output=True, text=True,
                          env=dict(os.environ, KTP_MANIFEST=str(env["manifest"])))


def test_a_first_deploy_records_every_shipped_file_at_the_reviewed_commit(env):
    p = deploy_record(env)
    assert "%d row(s) written, 0 refused" % len(FILES) in p.stdout and not p.stderr, p.stdout + p.stderr
    head = git(env["repo"], "rev-parse", "HEAD")
    assert {(r[0], r[1], r[2], r[3], r[4]) for r in rows(env)} == {
        ("%s/%s" % (env["box"], rel), md5(text), "KTPInfrastructure", head, "sites/lan-web/" + rel)
        for rel, text in FILES.items()}
    assert report(env).returncode == 0


def test_only_files_whose_last_row_does_not_match_get_a_new_row(env):
    deploy_record(env)
    p = deploy_record(env)
    assert "already recorded" in p.stdout and len(rows(env)) == len(FILES)
    commit(env, {"app/main.py": "app two\n"})
    write(env["box"], {"app/main.py": "app two\n"})
    assert report(env).returncode == 1
    p = deploy_record(env)
    assert "1 row(s) written, 0 refused" in p.stdout
    assert len(rows(env)) == len(FILES) + 1 and rows(env)[-1][0].endswith("/app/main.py")
    assert report(env).returncode == 0


def test_a_row_naming_the_wrong_source_is_corrected(env):
    deploy_record(env)
    lines = env["manifest"].read_text().splitlines()
    env["manifest"].write_text("\n".join(
        l.replace("KTPInfrastructure", "SomeOtherRepo") if "/migrate.py\t" in l else l for l in lines) + "\n")
    assert "1 row(s) written" in deploy_record(env).stdout
    assert rows(env)[-1][2] == "KTPInfrastructure"


def test_a_file_the_deploy_deleted_is_retired_once(env):
    deploy_record(env)
    commit(env, {}, drop=["tools/reset.py"])
    (env["box"] / "tools" / "reset.py").unlink()
    assert "MISSING" in report(env).stdout
    assert "1 row(s) written, 0 refused" in deploy_record(env).stdout
    r = report(env)
    assert r.returncode == 0 and "REMOVED" in r.stdout, r.stdout
    assert "already recorded" in deploy_record(env).stdout


def test_a_recorded_path_outside_what_was_shipped_is_left_alone(env):
    deploy_record(env)
    before = rows(env)
    commit(env, {}, drop=["tools/reset.py"])
    p = deploy_record(env, rels="sites/lan-web/migrations sites/lan-web/migrate.py")
    assert "already recorded" in p.stdout and rows(env) == before


def test_a_file_that_is_not_the_shipped_bytes_is_refused_and_the_rest_are_recorded(env):
    write(env["box"], {"app/main.py": "edited on the box\n"})
    p = deploy_record(env)
    assert "%d row(s) written, 1 refused" % (len(FILES) - 1) in p.stdout
    assert "refusing to record" in p.stdout and "WARNING" in p.stderr
    assert not [r for r in rows(env) if r[0].endswith("/app/main.py")]


def test_an_excluded_path_is_neither_recorded_nor_retired(env):
    commit(env, {"app/venv/x.py": "x\n"})
    deploy_record(env)
    assert len(rows(env)) == len(FILES)


def test_an_unreviewed_deploy_records_nothing_and_says_so(env):
    p = deploy_record(env, force_src=1, ssh="echo SSH_RAN; false")
    assert "NOT RECORDED" in p.stdout and "SSH_RAN" not in p.stdout
    assert not env["manifest"].exists()


def test_an_older_ktp_install_is_named_and_nothing_is_run(env):
    env["tool"] = env["tmp"] / "old"
    env["tool"].write_text("#!/bin/bash\n# has --record-only\necho RAN >> '%s/ran'\n" % env["tmp"])
    p = deploy_record(env)
    assert "too old to record a deploy" in p.stderr
    assert not (env["tmp"] / "ran").exists() and not env["manifest"].exists()


def test_a_box_without_ktp_install_is_a_warning(env):
    p = deploy_record(env, extra="KTP_INSTALL=/nonexistent/ktp-install\n")
    assert "is not on the box" in p.stderr


@pytest.mark.parametrize("ssh", ["return 255", '[ "${@: -1}" != "bash -s" ] || return 255; bash -c "${@: -1}"'])
def test_a_dropped_connection_is_a_warning(env, ssh):
    p = deploy_record(env, ssh=ssh)
    assert "WARNING" in p.stderr and not env["manifest"].exists()


def test_a_plan_that_cannot_be_made_is_a_warning(env):
    (env["repo"] / "provision" / "lan-web-sync.exclude").unlink()
    p = deploy_record(env)
    assert "could not work out" in p.stderr and not env["manifest"].exists()


def test_it_runs_after_the_last_drift_check_and_cannot_change_the_exit():
    src = DEPLOY.read_text(encoding="utf-8")
    last = src.rindex("\nrecord_deploy\n")
    assert src.rindex("scripts/ktp-lan-web-drift.py") < last < src.index('\nexit "$VERIFY_RC"')
    assert src.count("\nrecord_deploy\n") == 1 and src.count("\n  record_deploy\n") == 1


def test_the_recorded_commit_is_the_one_the_reviewed_gate_compared():
    src = DEPLOY.read_text(encoding="utf-8")
    assert src.index('SOURCE_COMMIT="$(') < src.index('diff --quiet "$SOURCE_COMMIT"')
    assert '--commit "$SOURCE_COMMIT"' in block("lan-web-record")
