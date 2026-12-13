"""Guard the data server's unattended-upgrades hold on MySQL."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOLD = REPO / "ops" / "data-server" / "apt" / "apt.conf.d" / "52ktp-unattended-mysql-blacklist"
POLICY = REPO / "ops" / "data-server" / "policy-rc.d" / "policy-rc.d"
KEY = "Unattended-Upgrade::Package-Blacklist"

# Installed on the data server, read with dpkg -l.
HELD = [
    "mysql-server",
    "mysql-server-8.0",
    "mysql-server-core-8.0",
    "mysql-client-8.0",
    "mysql-client-core-8.0",
    "mysql-common",
    "libmysqlclient21",
]
# Neighbours that must keep upgrading unattended.
NOT_HELD = ["libdbd-mysql-perl", "default-mysql-client", "php-mysql", "nginx", "libc6", "python3-mysqldb"]

# unattended-upgrades' python_regex_is_posix: inside this set an entry becomes an apt pin.
_POSIX_SAFE = re.compile(r"^[-a-zA-Z0-9\^\$\+\.:]*$")


def entries() -> list[str]:
    text = re.sub(r"^\s*//.*$", "", HOLD.read_text(encoding="utf-8"), flags=re.M)
    blocks = re.findall(KEY + r"\s*\{(.*?)\}\s*;", text, flags=re.S)
    assert len(blocks) == 1
    return re.findall(r'"([^"]*)"', blocks[0])


def held(name: str) -> bool:
    # unattended-upgrades tests each entry with re.match, anchored at the start only.
    return any(re.match(e, name) for e in entries())


@pytest.mark.parametrize("name", HELD)
def test_every_installed_mysql_package_is_held(name) -> None:
    assert held(name)


@pytest.mark.parametrize("name", NOT_HELD)
def test_neighbours_still_upgrade(name) -> None:
    assert not held(name)


def test_entries_become_apt_pins() -> None:
    assert entries() and all(_POSIX_SAFE.match(e) for e in entries())


def test_lf_only_and_every_entry_terminated() -> None:
    raw = HOLD.read_bytes()
    assert b"\r" not in raw
    body = re.sub(r"^\s*//.*$", "", raw.decode(), flags=re.M)
    assert body.count("{") == body.count("}") == 1
    assert len(re.findall(r'"[^"]*"\s*;', body)) == len(entries())


def test_apt_reads_it_as_a_list() -> None:
    apt_config = shutil.which("apt-config")
    if not apt_config:
        pytest.skip("apt-config not available")
    out = subprocess.run([apt_config, "-c", str(HOLD), "dump", KEY], capture_output=True,
                         text=True, check=True).stdout
    for e in entries():
        assert f'{KEY}:: "{e}";' in out


def test_policy_rc_d_still_defers_mysql_stop() -> None:
    # The hold does not replace the deferral; a hand upgrade passes KTP_ALLOW_SERVICE_RESTART=1.
    src = POLICY.read_text(encoding="utf-8")
    assert re.search(r"qw\([^)]*\bstop\b[^)]*\brestart\b", src)
    assert "KTP_ALLOW_SERVICE_RESTART" in src
