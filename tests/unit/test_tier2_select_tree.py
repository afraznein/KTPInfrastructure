"""scripts/tier2-select-tree.sh: a second Tier 2 runner gets its own tree, and an
unconfigured runner behaves exactly as it did before the script existed."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "tier2-select-tree.sh"

pytestmark = pytest.mark.skipif(
    os.name == "nt" or not shutil.which("bash") or not shutil.which("rsync"),
    reason="needs bash and rsync on a POSIX host",
)


def _tree(root: Path, name: str, owner: str | None = None) -> Path:
    sf = root / name
    (sf / "dod" / "addons" / "ktpamx" / "configs").mkdir(parents=True)
    (sf / "dod" / "addons" / "ktpamx" / "logs").mkdir(parents=True)
    hlds = sf / "hlds_linux"
    hlds.write_text("elf")
    hlds.chmod(0o755)
    if owner:
        (sf / ".tier2-runner").write_text(owner + "\n")
    return sf


def _run(tmp_path: Path, default_sf: Path, runner: str, **extra: str):
    env_file = tmp_path / "github_env"
    env_file.write_text("")
    env = {
        "PATH": os.environ["PATH"],
        "KTP_HLDS_SERVERFILES": str(default_sf),
        "RUNNER_NAME": runner,
        "GITHUB_ENV": str(env_file),
        **extra,
    }
    proc = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)
    return proc, env_file.read_text()


def test_unconfigured_runner_keeps_default_and_writes_nothing(tmp_path):
    sf = _tree(tmp_path, "serverfiles")
    proc, github_env = _run(tmp_path, sf, "ktp-tier2-neindataatl")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert github_env == ""


def test_owner_file_matching_runner_passes(tmp_path):
    sf = _tree(tmp_path, "serverfiles", owner="ktp-tier2-neindataatl")
    proc, github_env = _run(tmp_path, sf, "ktp-tier2-neindataatl")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert github_env == ""


def test_second_runner_without_env_is_refused_on_first_runners_tree(tmp_path):
    sf = _tree(tmp_path, "serverfiles", owner="ktp-tier2-neindataatl")
    proc, github_env = _run(tmp_path, sf, "ktp-tier2-neindataatl-2")
    assert proc.returncode == 1
    assert "belongs to runner" in proc.stdout
    assert github_env == ""


def test_second_runner_switches_tree_and_mirrors_without_transient_files(tmp_path):
    src = _tree(tmp_path, "serverfiles", owner="ktp-tier2-neindataatl")
    dst = _tree(tmp_path, "serverfiles-2", owner="ktp-tier2-neindataatl-2")
    cfg = src / "dod" / "addons" / "ktpamx" / "configs"
    (cfg / "plugins.ini").write_text("KTPMatchHandler.amxx\n")
    (cfg / "discord.ini").write_text("first runner's fake relay\n")
    (cfg / "ktp_file.ini").write_text("first runner's test list\n")
    (src / "dod" / "addons" / "ktpamx" / "logs" / "L1210.log").write_text("first runner's log\n")
    dst_cfg = dst / "dod" / "addons" / "ktpamx" / "configs"
    (dst_cfg / "ktp_file.ini").write_text("own list\n")
    (dst_cfg / "stale.ini").write_text("gone from the source\n")

    proc, github_env = _run(
        tmp_path, src, "ktp-tier2-neindataatl-2",
        KTP_TIER2_RUNNER_SERVERFILES=str(dst),
        KTP_TIER2_MIRROR_FROM=str(src),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert github_env == f"KTP_HLDS_SERVERFILES={dst}\n"
    assert (dst_cfg / "plugins.ini").read_text() == "KTPMatchHandler.amxx\n"
    assert not (dst_cfg / "stale.ini").exists()
    assert not (dst_cfg / "discord.ini").exists()
    assert (dst_cfg / "ktp_file.ini").read_text() == "own list\n"
    assert not (dst / "dod" / "addons" / "ktpamx" / "logs" / "L1210.log").exists()
    assert (dst / ".tier2-runner").read_text().strip() == "ktp-tier2-neindataatl-2"


def test_tree_outside_the_shared_parent_is_refused(tmp_path):
    src = _tree(tmp_path, "serverfiles")
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    dst = _tree(elsewhere, "serverfiles-2")
    proc, _ = _run(tmp_path, src, "r2", KTP_TIER2_RUNNER_SERVERFILES=str(dst))
    assert proc.returncode == 1
    assert "same parent" in proc.stdout


def test_mirror_from_own_tree_is_refused(tmp_path):
    src = _tree(tmp_path, "serverfiles")
    dst = _tree(tmp_path, "serverfiles-2")
    proc, _ = _run(tmp_path, src, "r2",
                   KTP_TIER2_RUNNER_SERVERFILES=str(dst), KTP_TIER2_MIRROR_FROM=str(dst))
    assert proc.returncode == 1


def test_mirror_source_without_hlds_is_refused(tmp_path):
    src = tmp_path / "serverfiles"
    src.mkdir()
    dst = _tree(tmp_path, "serverfiles-2")
    (dst / "keep").write_text("x")
    proc, _ = _run(tmp_path, src, "r2",
                   KTP_TIER2_RUNNER_SERVERFILES=str(dst), KTP_TIER2_MIRROR_FROM=str(src))
    assert proc.returncode == 1
    assert (dst / "keep").exists()
