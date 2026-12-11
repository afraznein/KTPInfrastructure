"""The fleet topology is written down once, and every copy agrees with it.

Each converted script is checked against the literal it carried before it
imported `scripts/ktp_fleet_topology.py`, so the move is proven to change no
(host, port) a script reaches. Copies that cannot import the module (shell case
arms, the support poller's own package, the host-key pins) are held to it
instead, so a host added or removed in one place and not the others fails here.
A freshness-guarded script that reaches the module must also name it in its
guard's `also=`, or a stale module would pass the guard unchecked.
"""

from __future__ import annotations

import importlib.util
import io
import os
import re
import sys
import types

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SCRIPTS = os.path.join(_ROOT, "scripts")

if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import ktp_fleet_topology as topo  # noqa: E402

FULL = [27015, 27016, 27017, 27018, 27019]
NO_27019 = [27015, 27016, 27017, 27018]

# The literals the converted scripts carried, copied verbatim from origin/main.
OLD_VERIFY_AND_PRECACHE = [
    {"name": "ATL", "host": "74.91.121.9",     "ports": [27015, 27016, 27017, 27018, 27019]},
    {"name": "DAL", "host": "74.91.126.55",    "ports": [27015, 27016, 27017, 27018, 27019]},
    {"name": "DEN", "host": "66.163.114.109",  "ports": [27015, 27016, 27017, 27018, 27019]},
    {"name": "NYC", "host": "74.91.123.64",    "ports": [27015, 27016, 27017, 27018, 27019]},
    {"name": "CHI", "host": "172.238.176.101", "ports": [27015, 27016, 27017, 27018]},
]
OLD_RENAMER = {
    "ATL": {"ip": "74.91.121.9",   "user": "dodserver", "ports": [27015, 27016, 27017, 27018, 27019]},
    "DAL": {"ip": "74.91.126.55",  "user": "dodserver", "ports": [27015, 27016, 27017, 27018, 27019]},
    "DEN": {"ip": "66.163.114.109","user": "dodserver", "ports": [27015, 27016, 27017, 27018, 27019]},
    "NY":  {"ip": "74.91.123.64",  "user": "dodserver", "ports": [27015, 27016, 27017, 27018, 27019]},
    "CHI": {"ip": "172.238.176.101","user": "dodserver","ports": [27015, 27016, 27017, 27018]},
}
OLD_KEY_TO_IP = {
    "atlanta": "74.91.121.9",
    "dallas": "74.91.126.55",
    "denver": "66.163.114.109",
    "newyork": "74.91.123.64",
    "chicago": "172.238.176.101",
}
OLD_NIGHTLY = [
    {'host': '74.91.121.9',     'name': 'Atlanta',  'ram_mb': 32055},
    {'host': '74.91.126.55',    'name': 'Dallas',   'ram_mb': 32054},
    {'host': '66.163.114.109',  'name': 'Denver',   'ram_mb': 15964},
    {'host': '74.91.123.64',    'name': 'NewYork',  'ram_mb': 32055},
    {'host': '172.238.176.101', 'name': 'Chicago',  'ram_mb': 7941},
]
OLD_DEPLOY_TO_FLEET = {
    'atlanta': {'host': '74.91.121.9',   'user': 'dodserver', 'description': 'Atlanta Baremetal',
                'ports': [27015, 27016, 27017, 27018, 27019]},
    'dallas':  {'host': '74.91.126.55',  'user': 'dodserver', 'description': 'Dallas Baremetal',
                'ports': [27015, 27016, 27017, 27018, 27019]},
    'denver':  {'host': '66.163.114.109','user': 'dodserver', 'description': 'Denver Baremetal',
                'ports': [27015, 27016, 27017, 27018, 27019]},
    'newyork': {'host': '74.91.123.64',  'user': 'dodserver', 'description': 'New York Baremetal',
                'ports': [27015, 27016, 27017, 27018, 27019]},
    'chicago': {'host': '172.238.176.101','user': 'dodserver', 'description': 'Chicago VPS (27019 disabled)',
                'ports': [27015, 27016, 27017, 27018]},
}
OLD_DEPLOY_TO_FLEET_PORTS = [27015, 27016, 27017, 27018, 27019]
# The two fps_baselines tools sent every host all five ports, Chicago included.
OLD_FPS_PAIRS = {(k, p) for k in OLD_KEY_TO_IP for p in FULL}
CHI_27019 = {("chicago", 27019)}


def _old_fleet_label(endpoint):
    REGION_BY_HOST = {
        "74.91.121.9":     "ATL",
        "74.91.126.55":    "DAL",
        "66.163.114.109":  "DEN",
        "74.91.123.64":    "NY",
        "172.238.176.101": "CHI",
    }
    try:
        host, port = endpoint.split(":")
        port = int(port)
        region = REGION_BY_HOST.get(host)
        if region and 27015 <= port <= 27019:
            return f"{region}{port - 27014}"
    except (ValueError, KeyError):
        pass
    return endpoint


def _load(rel, name, monkeypatch, stub=()):
    # precache_audit resolves the fleet password at import; a dummy keeps it off the real one.
    monkeypatch.setenv("KTP_FLEET_SSH_PASSWORD", "not-a-real-password")
    for mod in stub:
        try:
            importlib.import_module(mod)
        except ImportError:
            fake = types.ModuleType(mod)
            if mod == "pymysql":
                cursors = types.ModuleType("pymysql.cursors")
                cursors.DictCursor = object
                fake.cursors = cursors
                monkeypatch.setitem(sys.modules, "pymysql.cursors", cursors)
            monkeypatch.setitem(sys.modules, mod, fake)
    spec = importlib.util.spec_from_file_location(name, os.path.join(_ROOT, rel))
    m = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, m)
    spec.loader.exec_module(m)
    return m


def _pairs(rows, host_key="host"):
    return {(r[host_key], p) for r in rows for p in r["ports"]}


# -- the module itself --

def test_the_fleet_is_twenty_four_instances_and_chicago_stops_at_27018():
    assert len(topo.instances()) == 24
    assert list(topo.host("chicago").ports) == NO_27019
    for h in topo.GAME_HOSTS:
        if h.key != "chicago":
            assert list(h.ports) == FULL
    assert ("172.238.176.101", 27019) not in topo.instances()


def test_instance_labels_and_lookup():
    assert topo.instance_label("ATL", 27015) == "ATL1"
    assert topo.instance_label("CHI", 27018) == "CHI4"
    assert topo.host("newyork").alias == "NY"
    with pytest.raises(KeyError):
        topo.host("chicago-27019")


def test_the_module_holds_no_credential():
    src = open(os.path.join(_SCRIPTS, "ktp_fleet_topology.py"), encoding="utf-8").read()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    code = re.sub(r'"""[\s\S]*?"""', "", code)
    for word in ("password", "secret", "token", "key_filename", "import ktp_hosts"):
        assert word not in code.lower(), word
    assert not [n for n in dir(topo) if re.search(r"PASS|SECRET|TOKEN", n)]


# -- converted scripts produce what their literals did --

@pytest.mark.parametrize("rel", ["scripts/ktp-verify-deploy.py", "scripts/precache_audit.py"])
def test_verify_and_precache_hosts_unchanged(rel, monkeypatch):
    m = _load(rel, "_topo_" + os.path.basename(rel).replace("-", "_")[:-3], monkeypatch,
              stub=("paramiko",))
    assert m.GAME_HOSTS == OLD_VERIFY_AND_PRECACHE
    assert m.GAME_USER == "dodserver"


def test_precache_ref_hosts_still_index_the_same_hosts(monkeypatch):
    m = _load("scripts/precache_audit.py", "_topo_precache_ref", monkeypatch, stub=("paramiko",))
    assert {k: v["name"] for k, v in m.REF_HOSTS.items()} == {
        "atl": "ATL", "dal": "DAL", "den": "DEN", "nyc": "NYC", "chi": "CHI"}


def test_demo_renamer_hosts_unchanged(monkeypatch):
    m = _load("scripts/hltv-demo-renamer.py", "_topo_renamer", monkeypatch, stub=("paramiko",))
    assert m.GAME_HOSTS == OLD_RENAMER
    assert list(m.GAME_HOSTS) == list(OLD_RENAMER)


def test_perf_rollup_labels_unchanged(monkeypatch):
    m = _load("scripts/ktp-perf-rollup.py", "_topo_perf_rollup", monkeypatch, stub=("pymysql",))
    endpoints = [f"{ip}:{p}" for ip in OLD_KEY_TO_IP.values() for p in range(27013, 27022)]
    endpoints += ["10.0.0.1:27015", "garbage", "74.91.121.9:x"]
    assert [m.fleet_label(e) for e in endpoints] == [_old_fleet_label(e) for e in endpoints]


def test_net_profile_hosts_unchanged(monkeypatch):
    m = _load("scripts/ktp-net-profile.py", "_topo_net_profile", monkeypatch, stub=("paramiko",))
    assert m.FLEET == OLD_KEY_TO_IP
    assert list(m.FLEET) == list(OLD_KEY_TO_IP)
    assert m.SSH_USER == "dodserver"


def test_deploy_restart_script_hosts_unchanged(monkeypatch):
    m = _load("scripts/deploy-restart-script.py", "_topo_deploy_restart", monkeypatch,
              stub=("paramiko",))
    assert m.SERVERS == OLD_KEY_TO_IP
    assert list(m.SERVERS) == list(OLD_KEY_TO_IP)


def test_deploy_to_fleet_hosts_unchanged(monkeypatch):
    m = _load("scripts/deploy-to-fleet.py", "_topo_deploy_to_fleet", monkeypatch,
              stub=("paramiko",))
    assert m.SERVERS == OLD_DEPLOY_TO_FLEET
    assert list(m.SERVERS) == list(OLD_DEPLOY_TO_FLEET)
    assert m.PORTS == OLD_DEPLOY_TO_FLEET_PORTS
    for v in m.SERVERS.values():
        assert type(v["ports"]) is list
    assert type(m.PORTS) is list


def test_nightly_monitor_hosts_unchanged(monkeypatch):
    m = _load("monitoring/nightly_match_monitor.py", "_topo_nightly", monkeypatch,
              stub=("paramiko",))
    assert m.SERVERS == OLD_NIGHTLY
    assert m.SSH_USER == "dodserver"


def test_pull_fleet_fps_drops_only_the_deleted_chicago_instance(monkeypatch):
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8"))
    m = _load("monitoring/fps_baselines/pull_fleet_fps.py", "_topo_pull_fps", monkeypatch,
              stub=("paramiko",))
    assert {k: v["host"] for k, v in m.SERVERS.items()} == OLD_KEY_TO_IP
    assert {v["user"] for v in m.SERVERS.values()} == {"dodserver"}
    new = {(k, p) for k, v in m.SERVERS.items() for p in v["ports"]}
    assert new == OLD_FPS_PAIRS - CHI_27019


def test_check_cmd_ready_drops_only_the_deleted_chicago_instance(monkeypatch):
    m = _load("monitoring/fps_baselines/check_cmd_ready.py", "_topo_cmd_ready", monkeypatch,
              stub=("paramiko",))
    assert m.SERVERS == OLD_KEY_TO_IP
    new = {(k, p) for k, ports in m.PORTS.items() for p in ports}
    assert new == OLD_FPS_PAIRS - CHI_27019


# -- copies that do not import the module are held to it --

def _topo_pairs():
    return set(topo.instances())


def test_host_key_pins_cover_exactly_the_fleet_and_the_data_server():
    import ktp_hostkeys
    expected = {h.ip: h.key for h in topo.GAME_HOSTS}
    expected[topo.DATA_SERVER_IP] = "data"
    assert {ip: name for ip, (name, _fp) in ktp_hostkeys.PINS.items()} == expected


def test_support_poller_fleet_matches_the_module(monkeypatch):
    poller_root = os.path.join(_ROOT, "services", "support-poller")
    monkeypatch.syspath_prepend(poller_root)
    for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
        monkeypatch.delitem(sys.modules, name)
    from app import poller
    got = {(i.ip, i.port) for i in poller.fleet()}
    assert got == _topo_pairs()
    assert {i.ip: i.region for i in poller.fleet()} == {h.ip: h.city for h in topo.GAME_HOSTS}


@pytest.mark.parametrize("rel", [
    "monitoring/crashreporter/install.sh",
    "scripts/ktp-scheduled-restart.sh.example",
])
def test_shell_case_arms_name_exactly_the_fleet(rel):
    src = open(os.path.join(_ROOT, rel), encoding="utf-8").read()
    arms = set(re.findall(r"^\s*(\d+\.\d+\.\d+\.\d+)\)", src, re.M))
    assert arms == {h.ip for h in topo.GAME_HOSTS}


# -- the freshness guard checks the module wherever it is reached --

def _guard_call(src):
    """The text of the one require_current(...) call in `src`."""
    start = re.search(r"require_current\(\s*__file__", src).start() + len("require_current(")
    depth, i = 1, start
    while depth:
        depth += {"(": 1, ")": -1}.get(src[i], 0)
        i += 1
    return src[start:i - 1]


def _reaches_topology(src):
    # Directly, or through deploy-to-fleet.py, which imports it.
    body = re.sub(r"require_current\([^)]*\)", "", src)
    return ("import ktp_fleet_topology" in body or "from ktp_fleet_topology import" in body
            or '"deploy-to-fleet.py"' in body)


def _guarded_callers():
    out = {}
    for name in sorted(os.listdir(_SCRIPTS)):
        if not name.endswith(".py") or name == "ktp_script_freshness.py":
            continue
        src = open(os.path.join(_SCRIPTS, name), encoding="utf-8").read()
        if "require_current(" in src and _reaches_topology(src):
            out[name] = _guard_call(src)
    return out


def test_the_guarded_callers_of_the_module_are_the_expected_ones():
    # Pinned so a detection that quietly matches nothing cannot pass the test below.
    assert set(_guarded_callers()) == {
        "deploy-to-fleet.py", "stage-wave.py", "ktp-wave-ledger.py",
        "ktp-verify-deploy.py", "deploy-restart-script.py", "tick-ab-arm.py"}


@pytest.mark.parametrize("name", sorted(_guarded_callers()))
def test_each_guarded_caller_checks_the_module(name):
    assert '"ktp_fleet_topology.py"' in _guarded_callers()[name]
