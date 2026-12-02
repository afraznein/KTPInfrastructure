"""The restart scripts label Eastern timestamps with the zone date reports, not "EST".

`TZ=America/New_York date '... EST'` printed EST all summer, an hour off from what the
label claimed. `%Z` gives EST or EDT from the same TZ database that formats the time.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "scripts"
FILES = [SCRIPTS / "hltv-restart-all.sh", SCRIPTS / "ktp-scheduled-restart.sh.example"]
DATE_FMT = re.compile(r"TZ='America/New_York' date '(\+[^']*)'")


def formats():
    out = []
    for f in FILES:
        out += [(f.name, m) for m in DATE_FMT.findall(f.read_text(encoding="utf-8"))]
    return out


def test_the_eastern_formats_are_found():
    """Control: a scan that matched nothing would pass every assertion below."""
    names = {n for n, _ in formats()}
    assert names == {f.name for f in FILES}


@pytest.mark.parametrize("name,fmt", formats())
def test_no_hard_coded_zone_abbreviation(name, fmt):
    assert not re.search(r"\b(EST|EDT)\b", fmt), "%s: %s" % (name, fmt)
    assert "%Z" in fmt, "%s: %s" % (name, fmt)


@pytest.mark.skipif(not sys.platform.startswith("linux") or shutil.which("date") is None,
                    reason="needs GNU date with the tz database")
@pytest.mark.parametrize("name,fmt", formats())
def test_summer_renders_edt_and_winter_est(name, fmt):
    env = dict(os.environ, TZ="America/New_York")
    july = subprocess.run(["date", "-d", "@1783000000", fmt], env=env,
                          capture_output=True, text=True, check=True).stdout
    january = subprocess.run(["date", "-d", "@1768000000", fmt], env=env,
                             capture_output=True, text=True, check=True).stdout
    assert "EDT" in july and "EST" in january
