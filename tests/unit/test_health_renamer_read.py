"""ktp-data-server-health.sh pages a renamer region that is stale OR has no stamp at all.

The read leg used to loop over the regions present in `last_read_ok`, so a region that
never stamped (a state reset, or a host whose SSH never succeeded) was never compared
against anything and never paged. That is the same hole the demo-cleanup interlock had,
and that interlock is what purges the region's unrenamed match demos.

The leg is extracted from the shipped script by marker and run under bash with a fake
`systemctl`, so it tests what ships rather than a copy.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import time

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-data-server-health.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")

REGIONS = ["ATL", "CHI", "DAL", "DEN", "NY"]


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    text = SCRIPT.read_text(encoding="utf-8")
    assert begin in text and end in text, "%s markers are gone from the shipped script" % name
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def shipped(var):
    text = SCRIPT.read_text(encoding="utf-8")
    m = re.search(r'^%s="?(?:\$\{%s:-)?([^}"\n]+)\}?"?$' % (var, var), text, re.M)
    assert m, "%s is gone from the shipped script" % var
    return m.group(1)


def run(tmp_path, state, expected_env=None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "systemctl").write_text("#!/bin/sh\necho active\n", encoding="utf-8",
                                       newline="\n")
    (bin_dir / "systemctl").chmod(0o755)
    state_file = tmp_path / "state.json"
    if isinstance(state, str):
        state_file.write_text(state, encoding="utf-8")
    else:
        state_file.write_text(json.dumps(state), encoding="utf-8")
    script = ("down=()\n"
              'RENAMER_STATE_FILE="$T_STATE"\n'
              "RENAMER_STALE_SEC=%s\nRENAMER_READ_STALE_SEC=%s\n"
              % (shipped("RENAMER_STALE_SEC"), shipped("RENAMER_READ_STALE_SEC"))
              + block("hltv-demo-renamer-liveness")
              + '\nprintf "%s\\n" "${down[@]}"\n')
    env = dict(os.environ, T_STATE=state_file.as_posix(),
               PATH="%s%s%s" % (bin_dir, os.pathsep, os.environ["PATH"]))
    env.pop("RENAMER_EXPECTED_REGIONS", None)
    if expected_env is not None:
        env["RENAMER_EXPECTED_REGIONS"] = expected_env
    else:
        env["RENAMER_EXPECTED_REGIONS"] = shipped("RENAMER_EXPECTED_REGIONS")
    p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=env,
                       timeout=60)
    assert p.returncode == 0, p.stderr
    assert p.stderr == "", "the leg wrote to stderr, so a quiet result proves nothing: %s" % p.stderr
    return sorted(t for t in p.stdout.split("\n") if t.strip())


def fresh(regions):
    now = int(time.time())
    return {r: now for r in regions}


def test_every_region_fresh_is_quiet(tmp_path):
    """The direction that must stay silent, or the leg is hourly noise."""
    assert run(tmp_path, {"last_read_ok": fresh(REGIONS),
                          "expected_regions": REGIONS}) == []


def test_a_stale_region_pages(tmp_path):
    """Control: the pre-existing direction still fires."""
    stamps = fresh(REGIONS)
    stamps["DEN"] -= 7200
    assert run(tmp_path, {"last_read_ok": stamps}) == ["hltv-demo-renamer-read=DEN"]


def test_a_region_with_no_stamp_pages(tmp_path):
    """The defect: a region missing from last_read_ok passed because it was never looked at."""
    stamps = fresh(r for r in REGIONS if r != "CHI")
    assert run(tmp_path, {"last_read_ok": stamps}) == ["hltv-demo-renamer-read=CHI"]


def test_the_renamers_own_expected_list_is_honoured(tmp_path):
    """A region the renamer says it tails pages even when the health default lacks it."""
    stamps = fresh(REGIONS)
    assert run(tmp_path, {"last_read_ok": stamps, "expected_regions": REGIONS + ["LAX"]}) == \
        ["hltv-demo-renamer-read=LAX"]


def test_an_empty_stamp_map_pages_every_expected_region(tmp_path):
    """A renamer that has never completed a clean pass has read nothing."""
    assert run(tmp_path, {"last_read_ok": {}}) == \
        sorted("hltv-demo-renamer-read=%s" % r for r in REGIONS)


def test_an_unparseable_state_file_pages(tmp_path):
    """Fresh mtime but unreadable content says nothing about reading, so it must not be quiet."""
    assert run(tmp_path, "{not json") == ["hltv-demo-renamer-state=unreadable"]


def test_the_default_covers_the_fleet_topology():
    """The default is a typed list; hold it to the topology module the renamer itself uses."""
    import sys
    sys.path.insert(0, str(SCRIPT.parent))
    from ktp_fleet_topology import GAME_HOSTS
    assert set(shipped("RENAMER_EXPECTED_REGIONS").split()) == {h.alias for h in GAME_HOSTS}
