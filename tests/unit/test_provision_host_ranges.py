"""The conntrack bypass must cover every instance, and HLTV may name its range once.

The audit accepted any range that started at the first game port, so a host whose
bypass stopped early passed. `--with-hltv` replaced a range given with
`--hltv-notrack` without a word.
"""
from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
from pathlib import Path

import pytest

PROVISION = Path(__file__).parents[2] / "provision"


def _notrack_patterns():
    text = (PROVISION / "expected-rc-local.conf").read_text(encoding="utf-8")
    pats = [ln for ln in text.splitlines() if "NOTRACK" in ln and not ln.startswith("#")]
    assert len(pats) == 2, pats
    return pats


def _covered(last):
    lines = [f"iptables -t raw -A PREROUTING -p udp --dport 27015:{last} -j NOTRACK",
             f"iptables -t raw -A OUTPUT -p udp --sport 27015:{last} -j NOTRACK"]
    return [any(fnmatch.fnmatchcase(ln, pat) for ln in lines) for pat in _notrack_patterns()]


@pytest.mark.parametrize("last", [27018, 27019, 27020, 27021])
def test_a_range_that_reaches_the_last_instance_passes(last):
    assert _covered(last) == [True, True]


@pytest.mark.parametrize("last", [27015, 27016, 27017])
def test_a_range_that_stops_early_is_drift(last):
    assert _covered(last) == [False, False]


@pytest.mark.parametrize("args,refused", [
    (["--with-hltv", "--hltv-notrack", "27030:27034"], True),
    (["--hltv-notrack", "27030:27034", "--with-hltv"], True),
    (["--with-hltv"], False),
    (["--hltv-notrack", "27030:27034"], False),
])
def test_two_hltv_ranges_are_refused(tmp_path, args, refused):
    # The script stops at its own root check, so nothing past the arguments runs here.
    if shutil.which("bash") is None or os.name == "nt" or os.geteuid() == 0:
        pytest.skip("needs a POSIX bash and a non-root user")
    r = subprocess.run(["bash", str(PROVISION / "provision-gameserver.sh"), "-y", *args],
                       capture_output=True, text=True, timeout=60, cwd=tmp_path)
    assert r.returncode != 0
    assert ("cannot be used together" in r.stdout + r.stderr) is refused
