"""ktp-data-server-health.sh: days-to-expiry on the certs the game plugins depend on.

certbot renews at 30 days left and posts nothing when renewal fails, so a cert can
run out with no alert anywhere. A cert file that cannot be read is a failed check,
never a quiet one: its expiry is unknown, not fine.

The leg is extracted from the shipped script by marker, so renaming or deleting it
fails this file rather than testing a copy that no longer ships. Certs are real,
minted with openssl, so the date parsing under test is the one that ships.
"""
import datetime
import os
import pathlib
import re
import shutil
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "ktp-data-server-health.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")
NOW = 2_000_000_000  # fixed, so a slow run cannot move a cert across a threshold

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")


def block(name):
    begin, end = "# >>> %s" % name, "# <<< %s" % name
    text = SCRIPT.read_text(encoding="utf-8")
    assert begin in text and end in text, "%s markers are gone from the shipped script" % name
    return text.split(begin, 1)[1].split("\n", 1)[1].split(end, 1)[0]


def shipped_default(var):
    text = SCRIPT.read_text(encoding="utf-8")
    m = re.search(r'^%s="\$\{%s:-([^}]+)\}"' % (var, var), text, re.M)
    assert m, "%s default is gone from the shipped script" % var
    return m.group(1)


def _bash_path(p):
    return str(p).replace("\\", "/")


def mint(live_dir, name, days_left):
    """A self-signed cert whose notAfter is days_left days after NOW."""
    d = live_dir / name
    d.mkdir(parents=True)
    not_after = datetime.datetime.fromtimestamp(NOW + int(days_left * 86400),
                                                tz=datetime.timezone.utc)
    script = (
        'openssl req -x509 -newkey rsa:2048 -nodes -keyout "$1/k.pem" -out "$1/fullchain.pem" '
        '-subj "/CN=$2" -not_before 20000101000000Z -not_after "$3" 2>/dev/null')
    p = subprocess.run([BASH, "-c", script, "mint", _bash_path(d), name,
                        not_after.strftime("%Y%m%d%H%M%SZ")],
                       capture_output=True, text=True,
                       # Git Bash otherwise rewrites "/CN=..." into a Windows path.
                       env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    if p.returncode != 0 or not (d / "fullchain.pem").exists():
        pytest.skip("this openssl cannot set -not_after: %s" % p.stderr)


def run(live_dir, *names, warn=None, alert=None):
    script = (block("ktp-cert-expiry")
              + '\ncert_expiry_rows "$NOW" "$@"\n')
    env = dict(os.environ,
               CERT_LIVE_DIR=_bash_path(live_dir), NOW=str(NOW),
               CERT_EXPIRY_WARN_DAYS=str(warn if warn is not None
                                         else shipped_default("CERT_EXPIRY_WARN_DAYS")),
               CERT_EXPIRY_ALERT_DAYS=str(alert if alert is not None
                                          else shipped_default("CERT_EXPIRY_ALERT_DAYS")))
    p = subprocess.run([BASH, "-c", script, "leg", *names],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    assert p.stderr == "", "the leg wrote to stderr, so a quiet result proves nothing: %s" % p.stderr
    rows = [l.split("\t", 1) for l in p.stdout.split("\n") if l.strip()]
    for r in rows:
        assert len(r) == 2 and r[1].strip(), "every finding carries a detail: %r" % r
    return [r[0] for r in rows], [r[1] for r in rows]


def test_a_healthy_cert_is_quiet(tmp_path):
    mint(tmp_path, "api.ktpdod.com", 60)
    assert run(tmp_path, "api.ktpdod.com")[0] == []


def test_under_the_warning_threshold_warns(tmp_path):
    mint(tmp_path, "api.ktpdod.com", 15)
    keys, notes = run(tmp_path, "api.ktpdod.com")
    assert keys == ["cert:api.ktpdod.com=expiring"]
    assert "15 days left" in notes[0]


def test_under_the_alert_threshold_adds_a_critical_key_beside_the_warning(tmp_path):
    """Added, not swapped: swapping would post a false recovery for the warning."""
    mint(tmp_path, "api.ktpdod.com", 5)
    assert run(tmp_path, "api.ktpdod.com")[0] == [
        "cert:api.ktpdod.com=expiring", "cert:api.ktpdod.com=expiring-critical"]


def test_an_expired_cert_is_critical(tmp_path):
    mint(tmp_path, "api.ktpdod.com", -3)
    assert "cert:api.ktpdod.com=expiring-critical" in run(tmp_path, "api.ktpdod.com")[0]


def test_the_thresholds_are_the_shipped_ones():
    assert int(shipped_default("CERT_EXPIRY_WARN_DAYS")) == 21
    assert int(shipped_default("CERT_EXPIRY_ALERT_DAYS")) == 10
    # Under certbot's own 30-day renewal point, or the leg pages on every normal cycle.
    assert int(shipped_default("CERT_EXPIRY_WARN_DAYS")) < 30


def test_both_api_names_are_watched_by_default():
    names = shipped_default("CERT_EXPIRY_NAMES").split()
    assert names == ["api.ktpdod.com", "hltv-api.ktpdod.com"]


def test_a_missing_cert_file_is_a_failed_check_not_a_pass(tmp_path):
    keys, notes = run(tmp_path, "hltv-api.ktpdod.com")
    assert keys == ["cert:hltv-api.ktpdod.com=unreadable"]
    assert "fullchain.pem" in notes[0]


def test_a_file_openssl_cannot_read_is_a_failed_check(tmp_path):
    d = tmp_path / "api.ktpdod.com"
    d.mkdir()
    (d / "fullchain.pem").write_text("not a certificate\n")
    assert run(tmp_path, "api.ktpdod.com")[0] == ["cert:api.ktpdod.com=unparsable"]


def test_each_name_is_judged_on_its_own(tmp_path):
    mint(tmp_path, "api.ktpdod.com", 60)
    assert run(tmp_path, "api.ktpdod.com", "hltv-api.ktpdod.com")[0] == [
        "cert:hltv-api.ktpdod.com=unreadable"]


def test_the_token_carries_no_day_count(tmp_path):
    """The report is a set-diff, so a ticking value would re-page every hourly run."""
    mint(tmp_path, "api.ktpdod.com", 15)
    for key in run(tmp_path, "api.ktpdod.com")[0]:
        assert not re.search(r"\d+d|=\d", key)


def test_the_caller_feeds_every_finding_into_down():
    """The function can be right and the leg still dead if nothing reads its output."""
    text = SCRIPT.read_text(encoding="utf-8")
    tail = text.split("# <<< ktp-cert-expiry", 1)[1].split("\n\n", 2)[1]
    assert 'cert_expiry_rows "$(date +%s)" $CERT_EXPIRY_NAMES' in tail
    assert 'down+=("$cert_key")' in tail
