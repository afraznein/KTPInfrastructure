"""ktp-render-banlist.sh: the admin key stays out of argv; a shrinking or over-cap list is refused.

The renderer used to pass the key on curl's command line, readable by any local
account through /proc, and published whatever the API returned, so one empty but
well-formed response would have cleared the ban list on every instance. curl and
python3 are stubs on PATH; nothing reaches a network or a real distribute tree.
"""
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ktp-render-banlist.sh"
BASH = os.environ.get("KTP_TEST_BASH", "bash")

pytestmark = pytest.mark.skipif(shutil.which(BASH) is None, reason="needs bash")

KEY = "test-admin-key-not-real"

CURL = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$FAKE_DIR/curl-args"
out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    -H) case "$2" in @*) cp "${2#@}" "$FAKE_DIR/hdr-seen" ;; esac; shift ;;
  esac
  shift
done
[ -n "${FAKE_BODY:-}" ] && cp "$FAKE_BODY" "$out"
printf '%s' "${FAKE_HTTP:-200}"
"""


def listing(rows, gen=7):
    lines = ["; KTP ban list generation=%d rendered_utc=2026-12-01T00:00:00.%03dZ" % (gen, rows)]
    lines += ["STEAM_TEST_%d" % i for i in range(rows)]
    lines.append("; END rows=%d" % rows)
    return "\n".join(lines) + "\n"


@pytest.fixture
def box(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    curl = bindir / "curl"
    curl.write_text(CURL, encoding="utf-8", newline="\n")
    curl.chmod(0o755)
    py = bindir / "python3"
    py.write_text('#!/usr/bin/env bash\nexec "%s" "$@"\n' % pathlib.Path(sys.executable).as_posix(),
                  encoding="utf-8", newline="\n")
    py.chmod(0o755)
    settings = tmp_path / "appsettings.json"
    settings.write_text('{"AdminApiKey": "%s"}' % KEY, encoding="utf-8")
    dest = tmp_path / "ktp_ac_bans.ini"
    env = dict(os.environ)
    env.update({
        "PATH": "%s%s%s" % (bindir, os.pathsep, os.environ["PATH"]),
        "FAKE_DIR": str(tmp_path),
        "KTP_BANLIST_SETTINGS": str(settings),
        "KTP_BANLIST_DEST": str(dest),
        "KTP_BANLIST_LOG": str(tmp_path / "banlist.log"),
    })
    return {"env": env, "dir": tmp_path, "dest": dest, "settings": settings}


def run(box, body=None, args=(), **env):
    e = dict(box["env"])
    if body is not None:
        f = box["dir"] / "body.ini"
        f.write_text(body, encoding="utf-8", newline="\n")
        e["FAKE_BODY"] = str(f)
    e.update(env)
    return subprocess.run([BASH, str(SCRIPT), *args], capture_output=True, text=True,
                          env=e, timeout=60)


def log(box):
    p = box["dir"] / "banlist.log"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_key_reaches_curl_by_file_not_argv(box):
    r = run(box, listing(3))
    assert r.returncode == 0, r.stderr + log(box)
    args = (box["dir"] / "curl-args").read_text(encoding="utf-8")
    assert KEY not in args
    assert (box["dir"] / "hdr-seen").read_text(encoding="utf-8").strip() == "X-Admin-Key: " + KEY
    assert box["dest"].read_text(encoding="utf-8").count("STEAM_") == 3


def test_unreadable_key_is_its_own_code(box):
    box["settings"].write_text("{}", encoding="utf-8")
    r = run(box, listing(3))
    assert r.returncode == 3
    assert not box["dest"].exists()
    assert not (box["dir"] / "curl-args").exists()


def test_api_failure_is_could_not_look(box):
    r = run(box, listing(3), FAKE_HTTP="500")
    assert r.returncode == 2
    assert not box["dest"].exists()


def test_a_drop_to_zero_is_refused_and_the_old_list_kept(box):
    box["dest"].write_text(listing(10), encoding="utf-8", newline="\n")
    before = box["dest"].read_bytes()
    r = run(box, listing(0))
    assert r.returncode == 1
    assert box["dest"].read_bytes() == before
    assert "REFUSED" in log(box)


def test_a_sharp_drop_is_refused(box):
    box["dest"].write_text(listing(10), encoding="utf-8", newline="\n")
    r = run(box, listing(7))
    assert r.returncode == 1
    assert box["dest"].read_text(encoding="utf-8").count("STEAM_") == 10


def test_a_drop_inside_the_floor_publishes(box):
    box["dest"].write_text(listing(10), encoding="utf-8", newline="\n")
    r = run(box, listing(8))
    assert r.returncode == 0, log(box)
    assert box["dest"].read_text(encoding="utf-8").count("STEAM_") == 8


@pytest.mark.parametrize("prev,new", [(3, 2), (4, 2), (10, 9)])
def test_a_drop_of_two_rows_or_fewer_publishes(box, prev, new):
    # One revoke on a short list is over any percentage; it must not hold the list forever.
    box["dest"].write_text(listing(prev), encoding="utf-8", newline="\n")
    r = run(box, listing(new))
    assert r.returncode == 0, log(box)
    assert box["dest"].read_text(encoding="utf-8").count("STEAM_") == new


@pytest.mark.parametrize("prev", [1, 2])
def test_a_small_drop_to_zero_is_still_refused(box, prev):
    box["dest"].write_text(listing(prev), encoding="utf-8", newline="\n")
    r = run(box, listing(0))
    assert r.returncode == 1
    assert box["dest"].read_text(encoding="utf-8").count("STEAM_") == prev


def test_an_empty_list_staying_empty_is_fine(box):
    box["dest"].write_text(listing(0, gen=6), encoding="utf-8", newline="\n")
    r = run(box, listing(0))
    assert r.returncode == 0, log(box)
    assert "STEAM_" not in box["dest"].read_text(encoding="utf-8")
    assert "REFUSED" not in log(box)


def test_non_numeric_small_drop_is_usage_error(box):
    assert run(box, listing(3), KTP_BANLIST_SMALL_DROP="two").returncode == 2


def test_override_publishes_a_shrink(box):
    box["dest"].write_text(listing(10), encoding="utf-8", newline="\n")
    r = run(box, listing(0), args=("--allow-shrink",))
    assert r.returncode == 0, log(box)
    assert "STEAM_" not in box["dest"].read_text(encoding="utf-8")


def test_growth_and_first_publish_are_not_gated(box):
    assert run(box, listing(0)).returncode == 0
    assert run(box, listing(5)).returncode == 0
    assert box["dest"].read_text(encoding="utf-8").count("STEAM_") == 5


def test_unknown_argument_is_usage_error(box):
    assert run(box, listing(3), args=("--bogus",)).returncode == 2


def test_a_list_at_the_plugin_cap_publishes(box):
    r = run(box, listing(1024))
    assert r.returncode == 0, log(box)
    assert box["dest"].read_text(encoding="utf-8").count("STEAM_") == 1024


def test_a_list_over_the_plugin_cap_is_refused_and_the_old_list_kept(box):
    box["dest"].write_text(listing(1000), encoding="utf-8", newline="\n")
    before = box["dest"].read_bytes()
    r = run(box, listing(1025))
    assert r.returncode == 1
    assert box["dest"].read_bytes() == before
    assert "REFUSED" in log(box) and "1025" in log(box)
    assert "1024" in r.stderr


def test_an_over_cap_first_publish_is_refused(box):
    r = run(box, listing(1025))
    assert r.returncode == 1
    assert not box["dest"].exists()


def test_an_over_cap_list_already_in_place_still_fails_the_run(box):
    # Exiting 0 as "unchanged" would leave the plugin frozen with nothing alerting.
    box["dest"].write_text(listing(1025), encoding="utf-8", newline="\n")
    r = run(box, listing(1025))
    assert r.returncode == 1


def test_allow_shrink_does_not_lift_the_cap(box):
    r = run(box, listing(1025), args=("--allow-shrink",))
    assert r.returncode == 1
    assert not box["dest"].exists()
