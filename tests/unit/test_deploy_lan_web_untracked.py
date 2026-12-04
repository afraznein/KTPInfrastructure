"""deploy-lan-web.sh refuses --apply while untracked files sit under the source tree.

The reviewed-tree gate compared the tree with `git diff`, which cannot see untracked
files, while rsync ships everything not in lan-web-sync.exclude -- a gitignored `.env`
included. So a stray file reached production under a gate that read "matches".

The gate is extracted from the shipped script by marker and run against a scratch repo.
"""
import os
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "provision" / "deploy-lan-web.sh"
EXCLUDES = ROOT / "provision" / "lan-web-sync.exclude"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None or shutil.which("git") is None,
                                reason="needs bash and git")


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    text = DEPLOY.read_text(encoding="utf-8")
    assert begin in text and end in text, "%s markers are gone from the shipped script" % name
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    app = r / "sites" / "lan-web" / "app"
    app.mkdir(parents=True)
    (app / "main.py").write_text("x = 1\n", encoding="utf-8")
    (r / "sites" / "lan-web" / ".gitignore").write_text(".env\n__pycache__/\n*.pyc\n",
                                                       encoding="utf-8")
    git(r, "init", "-q")
    git(r, "add", ".")
    git(r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed")
    return r


def run(repo):
    script = ("set -euo pipefail\n"
              'REPO_ROOT="$T_REPO"; BASE_REF=HEAD\n'
              'SRC_RELS=(sites/lan-web/app sites/lan-web/tools sites/lan-web/migrations '
              'sites/lan-web/migrate.py); SRC_REL="${SRC_RELS[*]}"\n'
              'EXCLUDES="$T_EXCLUDES"\n'
              + block("lan-web-untracked-gate"))
    env = dict(os.environ, T_REPO=repo.as_posix(), T_EXCLUDES=EXCLUDES.as_posix())
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=env,
                          timeout=60)


def test_a_clean_tree_passes(repo):
    p = run(repo)
    assert p.returncode == 0, p.stderr
    assert "no untracked files" in p.stdout


def test_an_untracked_file_refuses_and_is_named(repo):
    (repo / "sites" / "lan-web" / "app" / "scratch.py").write_text("y\n", encoding="utf-8")
    p = run(repo)
    assert p.returncode == 1
    assert "REFUSING" in p.stderr and "scratch.py" in p.stderr


def test_a_gitignored_file_rsync_would_ship_refuses(repo):
    """.env is invisible to git status and diff, and rsync deploys it all the same."""
    (repo / "sites" / "lan-web" / "app" / ".env").write_text("SECRET=1\n", encoding="utf-8")
    p = run(repo)
    assert p.returncode == 1
    assert ".env" in p.stderr


def test_what_rsync_excludes_does_not_refuse(repo):
    """Bytecode is in the sync exclude list, so it is never deployed and must not block."""
    cache = repo / "sites" / "lan-web" / "app" / "__pycache__"
    cache.mkdir()
    (cache / "main.cpython-312.pyc").write_bytes(b"\0")
    p = run(repo)
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("where", ["tools/scratch.py", "migrations/9999_scratch.sql"])
def test_an_untracked_file_beside_the_app_refuses_too(repo, where):
    """tools/ and migrations/ are shipped, so a stray file there reaches the box as well."""
    path = repo / "sites" / "lan-web" / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("y\n", encoding="utf-8")
    p = run(repo)
    assert p.returncode == 1
    assert "REFUSING" in p.stderr and where in p.stderr


def test_a_file_outside_the_source_tree_does_not_refuse(repo):
    (repo / "notes.txt").write_text("n\n", encoding="utf-8")
    assert run(repo).returncode == 0


def test_the_gate_sits_before_any_rsync():
    src = DEPLOY.read_text(encoding="utf-8")
    assert src.index("# >>> lan-web-untracked-gate") < src.index("== backup") \
        < src.index("== deploy ==")
