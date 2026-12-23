"""The LAN scripts take their port layout from one count.

A relay run without the count silently went back to five feeds, its firewall kept
whatever range an earlier run left, and the HLStatsX rows were always five, so the
sixth and seventh servers' logs would have been dropped.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parents[2]
PROVISION = ROOT / "provision"
TUNNEL = PROVISION / "lan-hltv-tunnel.sh"
DATASERVER = PROVISION / "provision-lan-dataserver.sh"
PUBLIC_PY = ROOT / "sites" / "lan-web" / "app" / "routes" / "public.py"
COMMENT = "KTP LAN HLTV public via frp"

needs_bash = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt",
                                reason="needs a POSIX bash")

UFW = r"""
echo "$*" >> "$UFW_LOG"
case "$1 $2" in
  "show added") sed 's/^/ufw /' "$UFW_RULES" ;;
  "delete allow") grep -v "^allow $3 " "$UFW_RULES" > "$UFW_RULES.n"; mv "$UFW_RULES.n" "$UFW_RULES" ;;
  allow*) [ "$2" != "$UFW_BROKEN" ] || exit 1
          grep -q "^allow $2 " "$UFW_RULES" || echo "allow $2 comment '$4'" >> "$UFW_RULES" ;;
esac
"""


@pytest.fixture
def relay(tmp_path):
    """Runs relay mode with systemctl and ufw stubbed, against a firewall holding `rules`."""
    bindir, frp, units = tmp_path / "bin", tmp_path / "frp", tmp_path / "units"
    for d in (bindir, frp, units):
        d.mkdir()
    for path, body in ((bindir / "ufw", UFW), (bindir / "systemctl", "exit 0"),
                       (frp / "frps", "exit 0")):
        path.write_text("#!/bin/bash\n" + body + "\n", newline="\n")
        path.chmod(0o755)
    (frp / "token").write_text("t" * 40)
    rules = tmp_path / "rules"
    rules.write_text(f"allow 22/tcp comment 'SSH'\nallow 28020:28024/udp comment '{COMMENT}'\n")
    log = tmp_path / "ufw.log"

    def run(**env):
        base = {k: v for k, v in os.environ.items()
                if k not in ("NUM_INSTANCES", "HLTV_PORTS", "BASE_PORT", "HLTV_BASE_PORT")}
        r = subprocess.run(
            ["bash", str(TUNNEL), "relay"], capture_output=True, text=True, timeout=60,
            env={**base, "PATH": f"{bindir}:{os.environ['PATH']}", "FRP_DIR": str(frp),
                 "SYSTEMD_DIR": str(units), "UFW_RULES": str(rules), "UFW_LOG": str(log),
                 "UFW_BROKEN": "", **env})
        toml = frp / "frps.toml"
        return SimpleNamespace(
            code=r.returncode, out=r.stdout + r.stderr, rules=rules.read_text().splitlines(),
            toml=toml.read_text() if toml.exists() else "",
            mode=toml.stat().st_mode & 0o777 if toml.exists() else None,
            calls=log.read_text().splitlines() if log.exists() else [])
    return run


def _hltv_rules(r):
    return [ln.split()[1] for ln in r.rules if COMMENT in ln]


@needs_bash
@pytest.mark.parametrize("n,end", [("7", 28026), ("5", 28024), ("10", 28029)])
def test_the_relay_ports_and_firewall_follow_the_count(relay, n, end):
    r = relay(NUM_INSTANCES=n)
    assert r.code == 0, r.out
    assert f"allowPorts = [ {{ start = 28020, end = {end} }}, {{ single = 28080 }} ]" in r.toml
    assert _hltv_rules(r) == [f"28020:{end}/udp"]
    assert "allow 22/tcp comment 'SSH'" in r.rules
    assert r.mode == 0o600


@needs_bash
def test_the_wider_range_opens_before_the_old_one_goes(relay):
    calls = relay(NUM_INSTANCES="7").calls
    added = next(i for i, c in enumerate(calls) if c.startswith("allow 28020:28026/udp"))
    assert added < calls.index("delete allow 28020:28024/udp")


@needs_bash
def test_a_second_relay_run_changes_no_rule(relay):
    first = relay(NUM_INSTANCES="7")
    assert relay(NUM_INSTANCES="7").rules == first.rules


@needs_bash
def test_the_relay_refuses_without_a_count_and_touches_nothing(relay):
    r = relay()
    assert r.code != 0 and "NUM_INSTANCES" in r.out
    assert not r.toml and not r.calls


@needs_bash
def test_a_firewall_that_refuses_the_rule_fails_the_run(relay):
    r = relay(NUM_INSTANCES="7", UFW_BROKEN="28020:28026/udp")
    assert r.code != 0
    assert _hltv_rules(r) == ["28020:28024/udp"]


def test_the_sites_watch_ports_start_where_the_relay_does():
    relay_base = re.search(r'PUBLIC_BASE="\$\{PUBLIC_BASE:-(\d+)\}"', TUNNEL.read_text(encoding="utf-8"))
    site_base = re.search(r"^WATCH_BASE_PORT = (\d+)", PUBLIC_PY.read_text(encoding="utf-8"), re.M)
    assert relay_base.group(1) == site_base.group(1)


# ── the HLTV proxies ─────────────────────────────────────────────────────
def _defaults(text: str, *names: str) -> str:
    """The script's own assignments for `names`, in order."""
    return "\n".join(re.findall(rf"^(?:{'|'.join(names)})=.*$", text, re.M))


@needs_bash
@pytest.mark.parametrize("env,want", [({"NUM_INSTANCES": "7"}, "7 27022"),
                                      ({"NUM_HLTV_INSTANCES": "7"}, "7 27022"),
                                      ({}, "5 27020"),
                                      ({"NUM_INSTANCES": "7", "HLTV_BASE_PORT": "27030"}, "7 27030")])
def test_a_standalone_dataserver_run_places_hltv_after_the_games(env, want):
    head = DATASERVER.read_text(encoding="utf-8").split("Pre-flight Checks", 1)[0]
    code = _defaults(head, "GAME_BASE_PORT", "NUM_HLTV_INSTANCES", "HLTV_BASE_PORT")
    r = subprocess.run(["bash", "-euc", code + '\necho "$NUM_HLTV_INSTANCES $HLTV_BASE_PORT"'],
                       capture_output=True, text=True, env={"PATH": os.environ["PATH"], **env})
    assert r.stdout.strip() == want, r.stderr


@needs_bash
def test_the_box_config_generator_pairs_seven_proxies_with_seven_servers(tmp_path):
    text = DATASERVER.read_text(encoding="utf-8")
    script = text.split("generate-hltv-configs.sh\" << 'SCRIPT'\n", 1)[1].split("\nSCRIPT\n", 1)[0]
    script = script.replace('HLTV_DIR="/home/hltvserver/hlds"', f'HLTV_DIR="{tmp_path}"')
    subprocess.run(["bash", "-euc", script], check=True, capture_output=True,
                   env={"PATH": os.environ["PATH"], "NUM_INSTANCES": "7", "ADMIN_PASS": "a",
                        "PROXY_PASS": "p", "GAME_IP": "192.0.2.1"})
    got = {p.name: re.search(r'^connect "192\.0\.2\.1:(\d+)"', p.read_text(), re.M).group(1)
           for p in (tmp_path / "configs").iterdir()}
    assert got == {f"hltv-{27022 + i}.cfg": str(27015 + i) for i in range(7)}


# ── the HLStatsX rows ────────────────────────────────────────────────────
@pytest.fixture
def prep():
    spec = importlib.util.spec_from_file_location("prep_lan", ROOT / "scripts" / "prep-lan-artifacts.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows(prep, tmp_path, monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["prep", "--only", "serverrows", "--out", str(tmp_path), *argv])
    prep.main()
    sql = (tmp_path / "sql" / "hlstats-servers.sql").read_text(encoding="utf-8")
    return re.findall(r"', (\d+), '(KTP LAN \d+)'", sql)


def test_every_server_the_deploy_builds_gets_a_stats_row(prep, tmp_path, monkeypatch):
    conf = (PROVISION / "lan-deploy.conf.example").read_text(encoding="utf-8")
    n = int(re.search(r"^NUM_INSTANCES=(\d+)", conf, re.M).group(1))
    monkeypatch.setattr(prep, "conf_int", lambda key, d=None, real=prep.conf_int: real(key, tmp_path))
    (tmp_path / "lan-deploy.conf.example").write_text(conf, encoding="utf-8")
    assert n == 7
    assert _rows(prep, tmp_path, monkeypatch) == [(str(27015 + i), f"KTP LAN {i + 1}") for i in range(n)]


def test_an_explicit_count_wins(prep, tmp_path, monkeypatch):
    assert len(_rows(prep, tmp_path, monkeypatch, "--instances", "3", "--base-port", "27015")) == 3


def test_the_operators_conf_wins_over_the_example(prep, tmp_path):
    (tmp_path / "lan-deploy.conf.example").write_text("NUM_INSTANCES=7\n")
    assert prep.conf_int("NUM_INSTANCES", tmp_path) == 7
    (tmp_path / "lan-deploy.conf").write_text('NUM_INSTANCES="6"  # smaller venue\n')
    assert prep.conf_int("NUM_INSTANCES", tmp_path) == 6
