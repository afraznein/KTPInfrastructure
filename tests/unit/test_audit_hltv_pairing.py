"""The fleet audit's HLTV recorder pairing check.

Each instance's `hltv_recorder.ini` names the HLTV proxy it drives
(`hltv_port`) and the alias shown to players (`hltv_friendly`). The plugin
accepts any pair, so a copied config silently points `.hltvrestart` and the
match-window lines at another server's proxy. The audit derives the expected
pair from the inventory order and reports a mismatch as a finding, and an
instance it could not judge as could-not-look.

Every finding test has a control that the same shape with the right values
is clean, so a check that reports everything cannot pass.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.unit.test_audit_fleet_drift import _load_module

REPO = Path(__file__).resolve().parents[2]
SECTION = "HLTV RECORDER PAIRING"

HOSTS = [
    {"name": "Atlanta", "group": "baremetal", "ports": [27015, 27016, 27017]},
    {"name": "Dallas", "group": "baremetal", "ports": [27015, 27016]},
    {"name": "Chicago", "group": "vps", "ports": [27015]},
]
GOOD = {
    "Atlanta": [(27015, "27020", "ATL1"), (27016, "27021", "ATL2"), (27017, "27022", "ATL3")],
    "Dallas": [(27015, "27023", "DAL1"), (27016, "27024", "DAL2")],
    "Chicago": [(27015, "27025", "CHI1")],
}


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    return _load_module(tmp_path_factory.mktemp("hltvcfg"))


def _snapshot(audit, rows, extra=()):
    lines = [f"=== {SECTION} ==="]
    for port, hport, friendly in rows:
        lines.append(f"{port}|dir")
        if hport is not None:
            lines.append(f"{port}|hltv_port = {hport}")
        if friendly is not None:
            lines.append(f"{port}|hltv_friendly = {friendly}")
    lines.extend(extra)
    return audit.parse_snapshot("\n".join(lines) + "\n")


def _fleet(audit, overrides=None):
    rows = {h: list(r) for h, r in GOOD.items()}
    rows.update(overrides or {})
    return {h: _snapshot(audit, r) for h, r in rows.items()}


def test_control_the_fleet_as_measured_is_clean(audit):
    findings, unchecked = audit.compute_hltv_pairing(HOSTS, _fleet(audit))
    assert findings == [] and unchecked == []


def test_a_port_pointing_at_another_servers_proxy_is_a_finding(audit):
    snaps = _fleet(audit, {"Dallas": [(27015, "27023", "DAL1"), (27016, "27020", "DAL2")]})
    findings, unchecked = audit.compute_hltv_pairing(HOSTS, snaps)
    assert findings == [("Dallas", "dod-27016 hltv_port", "27024", "27020")]
    assert unchecked == []


def test_a_friendly_from_another_server_is_a_finding(audit):
    snaps = _fleet(audit, {"Atlanta": [(27015, "27020", "ATL1"), (27016, "27021", "DAL2"),
                                       (27017, "27022", "ATL3")]})
    findings, _ = audit.compute_hltv_pairing(HOSTS, snaps)
    assert findings == [("Atlanta", "dod-27016 hltv_friendly", "ATL2", "DAL2")]


def test_a_host_split_between_two_prefixes_is_a_finding_not_a_guess(audit):
    snaps = _fleet(audit, {"Dallas": [(27015, "27023", "DAL1"), (27016, "27024", "ATL2")]})
    findings, _ = audit.compute_hltv_pairing(HOSTS, snaps)
    assert [f[1] for f in findings] == ["dod-27015 hltv_friendly", "dod-27016 hltv_friendly"]
    assert all(f[0] == "Dallas" and "no prefix unique" in f[3] for f in findings)


def test_a_friendly_with_the_wrong_instance_number_is_a_finding(audit):
    snaps = _fleet(audit, {"Atlanta": [(27015, "27020", "ATL1"), (27016, "27021", "ATL3"),
                                       (27017, "27022", "ATL3")]})
    findings, _ = audit.compute_hltv_pairing(HOSTS, snaps)
    assert findings == [("Atlanta", "dod-27016 hltv_friendly", "ATL2", "ATL3")]


@pytest.mark.parametrize("value,actual", [
    (None, "<absent>"),
    ("", "<invalid> "),
    ("abc", "<invalid> abc"),
    ("80", "<invalid> 80"),
    ("27020 ; atl", "<invalid> 27020 ; atl"),
])
def test_a_missing_or_invalid_port_is_a_finding(audit, value, actual):
    snaps = _fleet(audit, {"Chicago": [(27015, value, "CHI1")]})
    findings, _ = audit.compute_hltv_pairing(HOSTS, snaps)
    assert findings == [("Chicago", "dod-27015 hltv_port", "27025", actual)]


def test_a_missing_ini_and_a_missing_instance_are_findings(audit):
    snaps = _fleet(audit)
    snaps["Chicago"] = audit.parse_snapshot(
        f"=== {SECTION} ===\n27015|dir\n27015|ini-missing\n")
    snaps["Dallas"] = _snapshot(audit, [(27015, "27023", "DAL1")])
    findings, unchecked = audit.compute_hltv_pairing(HOSTS, snaps)
    assert ("Chicago", "dod-27015 hltv_recorder.ini", "<present>", "<absent>") in findings
    assert ("Dallas", "dod-27016 instance", "<present>", "<absent>") in findings
    assert len(findings) == 2 and unchecked == []


def test_last_occurrence_wins_and_keys_are_case_insensitive_as_in_the_plugin(audit):
    snaps = _fleet(audit)
    snaps["Chicago"] = audit.parse_snapshot(
        f"=== {SECTION} ===\n27015|dir\n27015|hltv_port = 27020\n"
        "27015|HLTV_PORT = 27025\n27015|hltv_friendly=CHI1\n")
    assert audit.compute_hltv_pairing(HOSTS, snaps) == ([], [])


def test_without_ports_the_snapshot_dirs_define_the_order(audit):
    hosts = [{k: v for k, v in h.items() if k != "ports"} for h in HOSTS]
    snaps = _fleet(audit)
    assert audit.compute_hltv_pairing(hosts, snaps) == ([], [])
    snaps["Atlanta"] = _snapshot(audit, GOOD["Atlanta"], extra=["27015.bak|dir"])
    assert audit.compute_hltv_pairing(hosts, snaps) == ([], [])


def test_the_inventory_alias_overrides_the_majority(audit):
    hosts = [dict(h) for h in HOSTS]
    hosts[2]["hltv_alias"] = "CHI"
    snaps = _fleet(audit, {"Chicago": [(27015, "27025", "CHG1")]})
    findings, _ = audit.compute_hltv_pairing(hosts, snaps)
    assert findings == [("Chicago", "dod-27015 hltv_friendly", "CHI1", "CHG1")]


def test_two_hosts_on_one_prefix_are_findings_not_a_pass(audit):
    snaps = _fleet(audit, {"Chicago": [(27015, "27025", "DAL1")]})
    findings, _ = audit.compute_hltv_pairing(HOSTS, snaps)
    assert {f[0] for f in findings} == {"Dallas", "Chicago"}
    assert all("no prefix unique" in f[3] for f in findings)


def test_an_unreached_host_without_ports_stops_the_mapping(audit):
    hosts = [dict(h) for h in HOSTS]
    del hosts[1]["ports"]
    snaps = _fleet(audit)
    del snaps["Dallas"]
    findings, unchecked = audit.compute_hltv_pairing(hosts, snaps)
    assert findings == []
    assert len(unchecked) == 1 and unchecked[0].startswith("Dallas: instance list unknown")


def test_an_unreached_host_with_ports_keeps_later_hosts_mapped(audit):
    snaps = _fleet(audit, {"Chicago": [(27015, "27020", "CHI1")]})
    del snaps["Dallas"]
    findings, unchecked = audit.compute_hltv_pairing(HOSTS, snaps)
    assert findings == [("Chicago", "dod-27015 hltv_port", "27025", "27020")]
    assert unchecked == []


def test_a_snapshot_without_the_section_is_could_not_look(audit):
    snaps = _fleet(audit)
    snaps["Dallas"] = audit.parse_snapshot("=== HOST ===\nhostname: x\n")
    findings, unchecked = audit.compute_hltv_pairing(HOSTS, snaps)
    assert unchecked == [f"Dallas: snapshot has no {SECTION} section"]
    assert findings == []


def test_the_section_never_reaches_host_to_host_drift(audit):
    drift = audit.compute_drift(_fleet(audit))
    _, items = audit.render_drift_section("t", drift)
    assert items == []


def test_findings_reach_the_report_and_the_repo_drift_count(audit, monkeypatch):
    monkeypatch.setattr(audit, "HOSTS", HOSTS)
    snaps = _fleet(audit, {"Dallas": [(27015, "27023", "DAL1"), (27016, "27020", "DAL2")]})
    report, _, _, by_cat = audit.render_report(snaps, {})
    assert by_cat["hltv"] == [("Dallas", "dod-27016 hltv_port", "27024", "27020")]
    assert "## HLTV recorder pairing" in report and "`27024`" in report

    report, _, _, by_cat = audit.render_report(_fleet(audit), {})
    assert by_cat["hltv"] == []
    assert "_All 6 instance(s) checked match._" in report


def _snapshot_section_script():
    text = (REPO / "scripts" / "fleet-drift-snapshot.sh").read_text(encoding="utf-8")
    start = text.index(f'echo "=== {SECTION} ==="')
    return text[start:].replace("/home/dodserver", '"$T"')


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_the_snapshot_emits_the_pair_and_never_the_api_key(audit):
    section = _snapshot_section_script()
    script = "\n".join([
        "set -u",
        "T=$(mktemp -d)",
        "c=dod/addons/ktpamx/configs",
        'mkdir -p "$T/dod-27015/serverfiles/$c" "$T/dod-27016/serverfiles/$c"',
        "printf 'hltv_enabled = 1\\r\\nhltv_api_key = SEKRET-KEY\\r\\n"
        "; hltv_port = 1\\r\\n  hltv_port = 27020\\r\\nhltv_friendly = ATL1\\r\\n'"
        ' > "$T/dod-27015/serverfiles/$c/hltv_recorder.ini"',
        section,
        'rm -rf "$T"',
    ])
    # Bytes, not text: text mode on Windows would hand bash CRLF lines.
    out = subprocess.run(["bash", "-s"], input=script.encode(), capture_output=True,
                         timeout=30).stdout.decode()
    assert "SEKRET" not in out
    assert "\r" not in out
    lines = out.splitlines()
    assert lines == [f"=== {SECTION} ===", "27015|dir", "27015|  hltv_port = 27020",
                     "27015|hltv_friendly = ATL1", "27016|dir", "27016|ini-missing"]
    per_port, dirs = audit.parse_hltv_pairing(audit.parse_snapshot(out)[SECTION])
    assert dirs == ["27015", "27016"]
    assert per_port == {"27015": {"hltv_port": "27020", "hltv_friendly": "ATL1"},
                        "27016": None}


# -- hosts the pairing check did not judge keep their standing items ----------

def test_the_judged_set_names_only_hosts_whose_instances_were_checked(audit):
    hosts = [{k: v for k, v in h.items() if k != "ports"} for h in HOSTS]
    snaps = _fleet(audit)
    del snaps["Dallas"]
    judged = set()
    audit.compute_hltv_pairing(hosts, snaps, judged=judged)
    assert judged == {"Atlanta"}

    judged = set()
    audit.compute_hltv_pairing(HOSTS, _fleet(audit), judged=judged)
    assert judged == {"Atlanta", "Dallas", "Chicago"}


def test_an_unjudged_reachable_hosts_hltv_items_are_carried_not_resolved(audit):
    """Dallas failed SSH and, with no ports, Chicago behind it could not be mapped."""
    hltv_key = "hltv|Chicago|dod-27015 hltv_port|27025|27020"
    sysctl_key = "sysctl|Chicago|vm.swappiness|10|60"
    dallas_key = "sysctl|Dallas|vm.swappiness|10|60"
    kept = audit.carry_forward({hltv_key, sysctl_key, dallas_key}, {"Dallas"},
                               hltv_unjudged={"Dallas", "Chicago"})
    assert kept == {hltv_key, dallas_key}
    # Control: once Chicago is judged, its HLTV item can resolve.
    assert audit.carry_forward({hltv_key}, {"Dallas"}, hltv_unjudged={"Dallas"}) == set()


# -- ports from the fleet topology ----------------------------------------------

def test_without_inventory_ports_the_topology_ports_name_a_missing_instance(audit):
    """A host short one directory used to shift every later host's mapping."""
    import ktp_fleet_topology as topo
    a, d = topo.host("atlanta"), topo.host("dallas")
    hosts = [{"name": "Atlanta", "group": "baremetal", "host": a.ip},
             {"name": "Dallas", "group": "baremetal", "host": d.ip}]
    base = audit.HLTV_BASE_PORT
    atl = [(p, str(base + i), f"ATL{i + 1}") for i, p in enumerate(a.ports) if p != 27017]
    dal = [(p, str(base + len(a.ports) + i), f"DAL{i + 1}") for i, p in enumerate(d.ports)]
    snaps = {"Atlanta": _snapshot(audit, atl), "Dallas": _snapshot(audit, dal)}
    findings, unchecked = audit.compute_hltv_pairing(hosts, snaps)
    assert findings == [("Atlanta", "dod-27017 instance", "<present>", "<absent>")]
    assert unchecked == []
