"""Data-server services that stamp time wait for the clock to be synced.

The Xen host starts this VM's RTC on Eastern time and the guest reads it as UTC,
so every boot runs 4-5 h slow until chrony steps it. These drop-ins hold each
unit behind time-sync.target, which chrony-wait.service only reaches once the
clock is synced or its 180 s cap runs out.
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
DROPINS = ROOT / "scripts" / "systemd" / "dropins"
NAME = "10-after-time-sync.conf"

REQUIRED = {
    "mysql", "ktp-ac-api", "hlstatsx", "hltv@", "hltv-api", "hltv-demo-renamer",
    "lan-web", "ktp-profile-aggregator", "ktp-file-distributor", "hud-observer",
    "hud-observer-web", "support-poller",
}


def directives(text):
    out = {}
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        key, sep, value = line.partition("=")
        assert sep and section, f"stray line outside a section: {raw!r}"
        out.setdefault(section, {}).setdefault(key.strip(), []).append(value.strip())
    return out


def present():
    return {p.parent.name[: -len(".service.d")] for p in DROPINS.glob(f"*.service.d/{NAME}")}


def test_every_time_stamping_unit_has_the_dropin():
    assert REQUIRED <= present(), sorted(REQUIRED - present())


def test_dropin_orders_and_pulls_in_time_sync_and_nothing_else():
    files = sorted(DROPINS.glob(f"*.service.d/{NAME}"))
    assert files
    for f in files:
        raw = f.read_bytes()
        assert b"\r" not in raw, f
        d = directives(raw.decode("utf-8"))
        # After= alone orders against a target nothing pulls in; Wants= alone does not order.
        assert d == {"Unit": {"Wants": ["time-sync.target"], "After": ["time-sync.target"]}}, f


def test_wants_not_requires_so_a_failed_wait_cannot_block_boot():
    for f in DROPINS.glob(f"*.service.d/{NAME}"):
        text = f.read_text(encoding="utf-8")
        for bad in ("Requires=", "BindsTo=", "Requisite="):
            assert bad not in text, f


def test_parser_rejects_a_broken_dropin():
    assert directives("[Unit]\nWants=time-sync.target\n") != {
        "Unit": {"Wants": ["time-sync.target"], "After": ["time-sync.target"]}}
