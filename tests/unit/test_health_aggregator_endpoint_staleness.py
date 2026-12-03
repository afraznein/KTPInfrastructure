"""ktp-data-server-health.sh: one aggregator endpoint going quiet is visible.

The newest-row leg reads MAX(updated_at) over the whole watermark table, so a host the
aggregator can no longer read (refused by the pinned known_hosts after a rebuild, or
starved in catch-up) hides behind the others. This leg pages per endpoint, but only
while another endpoint is fresh, so a whole-daemon stall stays one page.

Extracted from the shipped script by marker, so renaming or deleting the leg fails here.
"""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-data-server-health.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
NAME = "ktp-aggregator-endpoint-staleness"

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")


def text():
    return SCRIPT.read_text(encoding="utf-8")


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    body = text()
    assert begin in body and end in body, "%s markers are gone from the shipped script" % name
    return body.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def shipped_default(var):
    m = re.search(r'^%s="\$\{%s:-([^}]*)\}"' % (var, var), text(), re.M)
    assert m, "%s default is gone from the shipped script" % var
    return m.group(1)


STALE = int(shipped_default("AGGREGATOR_ENDPOINT_STALE_SEC"))
FRESH = int(shipped_default("AGGREGATOR_STALE_SEC"))
EXCLUDED = shipped_default("AGGREGATOR_EXCLUDED_ENDPOINTS")


def rows(table, excluded=EXCLUDED):
    mysql_out = "".join("%s\t%s\n" % r for r in table)
    script = block(NAME) + "\naggregator_endpoint_rows\n"
    env = dict(os.environ, AGGREGATOR_ENDPOINT_STALE_SEC=str(STALE),
               AGGREGATOR_STALE_SEC=str(FRESH), AGGREGATOR_EXCLUDED_ENDPOINTS=excluded)
    p = subprocess.run([BASH, "-c", script], input=mysql_out, capture_output=True,
                       text=True, env=env)
    assert p.returncode == 0, p.stderr
    assert p.stderr == "", p.stderr
    return [t for t in p.stdout.split("\n") if t.strip()]


LIVE = [("10.0.0.1:27015", 120), ("10.0.0.1:27016", 300), ("10.0.0.2:27015", 60)]


def test_the_defaults_are_sane():
    assert 1800 <= STALE <= 7200
    assert FRESH < STALE


def test_a_fresh_fleet_is_quiet():
    assert rows(LIVE) == []


def test_one_quiet_host_pages_per_endpoint():
    table = LIVE + [("10.0.0.9:27015", STALE + 1), ("10.0.0.9:27016", STALE * 20)]
    assert rows(table) == ["ktp-profile-aggregator-endpoint=10.0.0.9:27015",
                           "ktp-profile-aggregator-endpoint=10.0.0.9:27016"]


def test_the_boundary_is_quiet():
    assert rows(LIVE + [("10.0.0.9:27015", STALE)]) == []


def test_the_token_carries_no_age():
    assert rows(LIVE + [("10.0.0.9:27015", STALE + 60)]) == \
        rows(LIVE + [("10.0.0.9:27015", STALE * 50)])


def test_a_null_updated_at_is_stale():
    assert rows(LIVE + [("10.0.0.9:27015", "NULL")]) == \
        ["ktp-profile-aggregator-endpoint=10.0.0.9:27015"]


def test_a_whole_daemon_stall_is_left_to_the_newest_row_leg():
    table = [(ep, FRESH + 1) for ep, _ in LIVE] + [("10.0.0.9:27015", STALE * 3)]
    assert rows(table) == []
    assert rows([]) == []


def test_stream_rows_are_ignored():
    assert rows(LIVE + [("10.0.0.1:27015|net", STALE * 5)]) == []


def test_a_retired_endpoint_is_excluded():
    retired = EXCLUDED.split()[0]
    assert rows(LIVE + [(retired, STALE * 100)]) == []
    assert rows(LIVE + [(retired, STALE * 100)], excluded="") == \
        ["ktp-profile-aggregator-endpoint=" + retired]


def test_the_query_is_bounded_scoped_and_gated():
    body = text()
    after = body.split("# <<< %s" % NAME, 1)[1].split("# ----", 1)[0]
    assert 'if [ -f "$AGGREGATOR_UNIT_FILE" ]' in after
    assert "SET SESSION max_execution_time=10000;" in after
    assert "NOT LIKE '%|%'" in after and "ktp_telemetry_watermarks" in after
    assert "aggregator_endpoint_rows)" in after
    assert 'down+=("ktp-profile-aggregator-endpoint=query-failed")' in after
