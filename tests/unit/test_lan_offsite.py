"""ktp-lan-offsite.sh: lan-web's uploaded photos and demo zips leave the data server.

Drives the shipped script end to end against a local "archive" reached through
a shim transport, on synthetic bytes only.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ktp-lan-offsite.sh"
CRON = Path(__file__).resolve().parents[2] / "scripts" / "cron.d" / "ktp-lan-offsite"

needs_rsync = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None or shutil.which("rsync") is None,
    reason="needs bash, GNU coreutils and rsync",
)

LOCALSH = """#!/bin/sh
shift
exec "$@"
"""


@pytest.fixture
def ctx(tmp_path: Path):
    localsh = tmp_path / "localsh"
    localsh.write_text(LOCALSH, encoding="utf-8", newline="\n")
    localsh.chmod(localsh.stat().st_mode | stat.S_IXUSR)
    root = tmp_path / "lan-web"
    for rel, size in (("photos/a1.jpg", 900), ("photos/a1-thumb.jpg", 120),
                      ("demos/000001.zip", 4096), ("demos/000002.zip", 5000)):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(os.urandom(size))
    (root / "demos" / "tmpabc.part").write_bytes(b"spooling")
    (root / "photos" / "a1.jpg.strip").write_bytes(b"rewriting")
    (root / "insights").mkdir()
    (root / "insights" / "daily.jsonl").write_text("{}\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("KTP_")}
    env.update(
        KTP_LAN_UPLOADS_ROOT=str(root),
        KTP_OFFSITE_RSYNC_HOSTS="localhost",
        KTP_OFFSITE_RSYNC_RSH=str(localsh),
        KTP_OFFSITE_RSYNC_LAN_DIR=str(tmp_path / "archive"),
        KTP_OFFSITE_RSYNC_DIR="__demo__",
        KTP_OFFSITE_RSYNC_DB_DIR="__db__",
        KTP_OFFSITE_RSYNC_CORPUS_DIR="__corpus__",
    )
    return {"env": env, "root": root, "archive": tmp_path / "archive"}


def _run(ctx, *args, **overrides):
    env = dict(ctx["env"])
    for k, v in overrides.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return subprocess.run(["bash", str(SCRIPT), *args], env=env,
                          capture_output=True, text=True, timeout=120)


def _files(root: Path):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


@needs_rsync
@pytest.mark.parametrize("var", ["KTP_OFFSITE_RSYNC_LAN_DIR", "KTP_OFFSITE_RSYNC_HOSTS",
                                 "KTP_OFFSITE_RSYNC_RSH"])
def test_refuses_when_a_target_variable_is_unset(ctx, var):
    r = _run(ctx, "--commit", **{var: None})
    assert r.returncode == 1
    assert "%s is unset" % var in r.stderr
    assert not ctx["archive"].exists()


@needs_rsync
@pytest.mark.parametrize("other", ["KTP_OFFSITE_RSYNC_DIR", "KTP_OFFSITE_RSYNC_DB_DIR",
                                   "KTP_OFFSITE_RSYNC_CORPUS_DIR"])
def test_refuses_a_directory_shared_with_another_leg(ctx, other):
    r = _run(ctx, "--commit", **{other: ctx["env"]["KTP_OFFSITE_RSYNC_LAN_DIR"]})
    assert r.returncode == 1
    assert "equals %s" % other in r.stderr
    assert not ctx["archive"].exists()


@needs_rsync
def test_refuses_a_missing_subdir_and_an_empty_set(ctx):
    shutil.rmtree(ctx["root"] / "photos")
    r = _run(ctx, "--commit")
    assert r.returncode == 1 and "photos does not exist" in r.stderr
    (ctx["root"] / "photos").mkdir()
    for p in (ctx["root"] / "demos").iterdir():
        p.unlink()
    r = _run(ctx, "--commit")
    assert r.returncode == 1 and "empty set" in r.stderr
    assert not ctx["archive"].exists()


@needs_rsync
def test_dry_run_is_the_default_and_lists_targets(ctx):
    r = _run(ctx)
    assert r.returncode == 0, r.stderr
    assert "DRY RUN" in r.stdout
    assert "selected 4 file(s)" in r.stdout
    assert "targets that WOULD be written: localhost -> %s" % ctx["archive"] in r.stdout
    assert not ctx["archive"].exists()


@needs_rsync
def test_commit_copies_uploads_only_and_verifies(ctx):
    r = _run(ctx, "--commit")
    assert r.returncode == 0, r.stderr
    assert "4/4 verified by rsync itemize" in r.stdout
    assert _files(ctx["archive"]) == [
        "demos/000001.zip", "demos/000002.zip", "ktp-lan-uploads-manifest.txt",
        "photos/a1-thumb.jpg", "photos/a1.jpg",
    ]
    for rel in ("demos/000001.zip", "photos/a1.jpg"):
        assert (ctx["archive"] / rel).read_bytes() == (ctx["root"] / rel).read_bytes()


@needs_rsync
def test_a_source_deletion_does_not_propagate(ctx):
    assert _run(ctx, "--commit").returncode == 0
    (ctx["root"] / "demos" / "000001.zip").unlink()
    r = _run(ctx, "--commit")
    assert r.returncode == 0, r.stderr
    assert (ctx["archive"] / "demos" / "000001.zip").is_file()


@needs_rsync
def test_a_broken_transport_fails_loudly(ctx, tmp_path):
    bad = tmp_path / "badsh"
    bad.write_text("#!/bin/sh\nexit 255\n", encoding="utf-8", newline="\n")
    bad.chmod(bad.stat().st_mode | stat.S_IXUSR)
    r = _run(ctx, "--commit", KTP_OFFSITE_RSYNC_RSH=str(bad))
    assert r.returncode == 1
    assert "FAILED: at least one target is incomplete" in r.stderr
    assert "OK:" not in r.stdout


@needs_rsync
def test_verify_catches_a_file_lost_after_rsync_exits_0(ctx, tmp_path):
    lossy = tmp_path / "lossysh"
    lossy.write_text(
        "#!/bin/sh\nshift\n\"$@\"; rc=$?\n"
        "if [ ! -e %(m)s ]; then touch %(m)s; rm -f %(f)s; fi\nexit $rc\n"
        % {"m": tmp_path / "marker", "f": ctx["archive"] / "demos" / "000002.zip"},
        encoding="utf-8", newline="\n")
    lossy.chmod(lossy.stat().st_mode | stat.S_IXUSR)
    r = _run(ctx, "--commit", KTP_OFFSITE_RSYNC_RSH=str(lossy))
    assert r.returncode == 1
    assert "1 of 4 file(s) missing or different on arrival" in r.stderr
    assert not (ctx["archive"] / "ktp-lan-uploads-manifest.txt").exists()


def test_never_deletes_on_the_far_side():
    text = SCRIPT.read_text(encoding="utf-8")
    code = [l for l in text.splitlines() if not l.lstrip().startswith("#")]
    for line in code:
        if "--delete" in line:
            # The purge's empty-dir sync is the only far-side delete.
            assert '"$WORK/empty/"' in line and '"${FILTERS[@]}"' in line, line
    joined = "\n".join(code)
    assert not re.search(r"--delete-|--remove-source|\brm\s+-", joined.replace('rm -rf "$WORK"', ""))


def _seed_archive(ctx):
    assert _run(ctx, "--commit").returncode == 0
    for rel in ("photos/a1.jpg", "photos/a1-thumb.jpg"):
        (ctx["root"] / rel).unlink()


@needs_rsync
@pytest.mark.parametrize("bad", ["insights/daily.jsonl", "site/index.html", "photos/../demos/x.zip",
                                 "../etc/passwd", "photos/..", "demos/sub/x.zip", "/photos/a1.jpg",
                                 "photos/.hidden", "photos/*", "photos/a1.jpg; ls"])
def test_purge_refuses_paths_outside_the_upload_dirs(ctx, bad):
    _seed_archive(ctx)
    before = _files(ctx["archive"])
    r = _run(ctx, "--purge", bad, "--commit")
    assert r.returncode == 1, r.stdout
    assert _files(ctx["archive"]) == before


@needs_rsync
def test_purge_refuses_while_the_source_still_exists(ctx):
    assert _run(ctx, "--commit").returncode == 0
    r = _run(ctx, "--purge", "demos/000001.zip", "--commit")
    assert r.returncode == 1 and "take it down on the site first" in r.stderr
    assert (ctx["archive"] / "demos" / "000001.zip").is_file()


@needs_rsync
def test_purge_dry_run_deletes_nothing(ctx):
    _seed_archive(ctx)
    before = _files(ctx["archive"])
    r = _run(ctx, "--purge", "photos/a1.jpg")
    assert r.returncode == 0, r.stderr
    assert "WOULD: deleting a1.jpg" in r.stdout and "WOULD: deleting a1-thumb.jpg" in r.stdout
    assert "DRY RUN" in r.stdout
    assert _files(ctx["archive"]) == before


@needs_rsync
def test_purge_removes_one_photo_and_its_thumb_and_it_stays_gone(ctx):
    _seed_archive(ctx)
    r = _run(ctx, "--purge", "photos/a1.jpg", "--commit")
    assert r.returncode == 0, r.stderr
    assert "verified absent" in r.stdout
    assert _files(ctx["archive"]) == ["demos/000001.zip", "demos/000002.zip",
                                      "ktp-lan-uploads-manifest.txt"]
    assert _run(ctx, "--commit").returncode == 0
    assert not (ctx["archive"] / "photos" / "a1.jpg").exists()
    assert not (ctx["archive"] / "photos" / "a1-thumb.jpg").exists()
    r = _run(ctx, "--purge", "photos/a1.jpg", "--commit")
    assert r.returncode == 0 and "nothing to purge" in r.stdout


@needs_rsync
def test_purge_of_a_demo_leaves_its_siblings(ctx):
    assert _run(ctx, "--commit").returncode == 0
    (ctx["root"] / "demos" / "000001.zip").unlink()
    r = _run(ctx, "--purge", "demos/000001.zip", "--commit")
    assert r.returncode == 0, r.stderr
    assert _files(ctx["archive"]) == ["demos/000002.zip", "ktp-lan-uploads-manifest.txt",
                                      "photos/a1-thumb.jpg", "photos/a1.jpg"]


def test_cron_line_commits_and_avoids_the_restart_hour():
    lines = [l for l in CRON.read_text(encoding="utf-8").splitlines()
             if l and not l.startswith("#") and not l.startswith("SHELL=")]
    assert len(lines) == 1
    minute, hour = lines[0].split()[:2]
    assert hour not in {"2", "3"}
    assert ". /etc/ktp/offsite.conf && /usr/local/bin/ktp-lan-offsite.sh --commit" in lines[0]
