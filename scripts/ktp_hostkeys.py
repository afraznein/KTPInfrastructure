#!/usr/bin/env python3
"""Pinned SSH host keys for every paramiko connection a fleet script makes.

Every fleet script used to call ``set_missing_host_key_policy(AutoAddPolicy())``,
which accepts whatever answers at the address and then sends it the fleet
password. This module is the one place that decides whether a host key is the
one we expect. Callers do:

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ktp_hostkeys import pinned_host_key_policy

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(pinned_host_key_policy())

and load no known_hosts file first, so that paramiko hands every presented key
to the policy and the pin is checked on every connect.

PINS are SHA256 fingerprints of each host's ed25519 key, confirmed by the
operator out of band. A fingerprint is enough because the policy is given the
presented key and hashes it. ``config/known_hosts.fleet`` carries the same keys
in full, for ssh/scp/rsync callers (``-o StrictHostKeyChecking=yes -o
UserKnownHostsFile=...``); a unit test fails if the two disagree. The table stays
here because installed copies in /usr/local/bin have no config/ beside them.

POLICY

A mismatch, a wrong key type, or an unpinned host is refused: the policy prints
one line to stderr and raises HostKeyRejected from inside SSHClient.connect, so
no password or key is offered to that host.

EMERGENCY OVERRIDE

  KTP_HOSTKEY_OVERRIDE="<reason>"   connect anyway. The refusal line is printed
                                    in full, followed by a KTP_HOSTKEY_OVERRIDDEN
                                    line carrying the reason. An empty or
                                    whitespace-only reason does not override.

Use it only after reading the presented fingerprint against the host's own
console; a re-keyed or rebuilt host is fixed by updating PINS and
config/known_hosts.fleet, not by leaving the override set.

``KTP_HOSTKEY_MODE`` (the warn/reject switch of the warn-first release) is
retired: ``warn`` no longer lets anything through, and a refusal says so.

Every refusal starts with ``KTP_HOSTKEY_MISMATCH`` or ``KTP_HOSTKEY_UNKNOWN`` and
names the host, the address, the pinned fingerprint and the presented one.

CLI

  ktp_hostkeys.py --check-known-hosts [FILE ...]
      Compare the ed25519 entries for every pinned host in FILE (default
      ~/.ssh/known_hosts; hashed entries work) against the pins. Feed it
      ``ssh-keyscan -t ed25519`` output to build a verified known_hosts file.
      Exit 0 every entry present matches, 1 a mismatch, 2 could not look.
  ktp_hostkeys.py --print-pins
"""
from __future__ import annotations

import base64
import hashlib
import os
import sys

try:
    from paramiko import SSHException as _RejectBase
except Exception:  # paramiko missing or stubbed out under test
    _RejectBase = Exception


PINNED_KEY_TYPE = "ssh-ed25519"

# address -> (label, SHA256 fingerprint of the host's ed25519 key)
PINS = {
    "74.91.121.9": ("atlanta", "SHA256:Hzzbn1EXasW9V/ql73R15mUPFK7Di4zmfzFO4eUFdFU"),
    "74.91.126.55": ("dallas", "SHA256:yvZADwqBTR3lBCjL9C670C9XmZ2ZN5O/RPMmP/GGxNw"),
    "66.163.114.109": ("denver", "SHA256:A89hruRPTtGPt7yQDp83bZxQcbzKtbVx0AA7qAWZu6E"),
    "74.91.123.64": ("newyork", "SHA256:c3Og1USOqxo7z0g2IDfwwm/Nh2zF16S5Q3T0bf2zmis"),
    "172.238.176.101": ("chicago", "SHA256:DwxwFyR/I6uYiouoFTAlrd1ALpnJOs4b4+Elss4PHec"),
    "74.91.112.242": ("data", "SHA256:dk12albYomBonWf6w+JcP3tNV4ArMB5wi2ZyX2i8OYA"),
}

OVERRIDE_ENV = "KTP_HOSTKEY_OVERRIDE"
RETIRED_MODE_ENV = "KTP_HOSTKEY_MODE"
TOKEN_MISMATCH = "KTP_HOSTKEY_MISMATCH"
TOKEN_UNKNOWN = "KTP_HOSTKEY_UNKNOWN"
TOKEN_OVERRIDDEN = "KTP_HOSTKEY_OVERRIDDEN"


class HostKeyRejected(_RejectBase):
    """Raised from inside SSHClient.connect when reject mode refuses a host key."""


def override_reason() -> str:
    """The emergency override's reason, or "" when there is none."""
    return " ".join(os.environ.get(OVERRIDE_ENV, "").split())


def mode() -> str:
    return "override" if override_reason() else "reject"


def fingerprint(key_bytes: bytes) -> str:
    """OpenSSH-style SHA256 fingerprint of a public key blob."""
    digest = hashlib.sha256(key_bytes).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _strip_port(hostname: str) -> str:
    # paramiko names a non-22 host "[addr]:port"
    if hostname.startswith("[") and "]" in hostname:
        return hostname[1:hostname.index("]")]
    return hostname


def _peer_address(client, hostname: str) -> str:
    """The address actually connected to, so a DNS name still finds its pin."""
    try:
        peer = client.get_transport().getpeername()
        if peer and peer[0]:
            return str(peer[0])
    except Exception:
        pass
    return _strip_port(hostname)


def check(address: str, key_type: str, key_bytes: bytes, hostname: str = ""):
    """Return None when the key matches its pin, else the line to report."""
    presented = "%s %s" % (key_type, fingerprint(key_bytes))
    name = _strip_port(hostname) or address
    pin = PINS.get(address) or PINS.get(name)
    if pin is None:
        return ("%s host=%s addr=%s pinned=none presented=%s"
                % (TOKEN_UNKNOWN, name, address, presented))
    label, expected = pin
    if key_type == PINNED_KEY_TYPE and fingerprint(key_bytes) == expected:
        return None
    return ("%s host=%s addr=%s pinned=%s %s presented=%s"
            % (TOKEN_MISMATCH, label, address, PINNED_KEY_TYPE, expected, presented))


class PinnedHostKeyPolicy:
    """A paramiko MissingHostKeyPolicy that checks the presented key against PINS.

    Duck-typed rather than subclassed so importing this module never needs paramiko.
    """

    def __init__(self, mode_override: str | None = None, stream=None):
        # Only "override" can let a bad key through; anything else, typos included, rejects.
        self._mode = "override" if mode_override == "override" else (
            "reject" if mode_override else mode())
        self._stream = stream

    def missing_host_key(self, client, hostname, key):
        address = _peer_address(client, hostname)
        problem = check(address, key.get_name(), key.asbytes(), hostname)
        if problem is None:
            return
        stream = self._stream or sys.stderr
        reason = override_reason() or "(none given)"
        if self._mode == "override":
            print("%s mode=reject action=refused" % problem, file=stream, flush=True)
            print('%s addr=%s reason="%s" action=connected-anyway: the refusal above is '
                  "still true and this host is NOT verified; unset %s once the pin is fixed"
                  % (TOKEN_OVERRIDDEN, address, reason, OVERRIDE_ENV),
                  file=stream, flush=True)
            return
        line = "%s mode=reject action=refused" % problem
        if os.environ.get(RETIRED_MODE_ENV, "").strip().lower() == "warn":
            line += " note=%s=warn-is-retired" % RETIRED_MODE_ENV
        print(line, file=stream, flush=True)
        print("  to connect anyway in an emergency: %s=\"<reason>\" (see ktp_hostkeys.py)"
              % OVERRIDE_ENV, file=stream, flush=True)
        raise HostKeyRejected(line)


def pinned_host_key_policy(mode_override: str | None = None) -> PinnedHostKeyPolicy:
    return PinnedHostKeyPolicy(mode_override)


def check_known_hosts(paths) -> int:
    try:
        import paramiko
    except ImportError:
        print("could not look: paramiko is not installed", file=sys.stderr)
        return 2
    mismatches = 0
    for path in paths:
        try:
            hk = paramiko.HostKeys(path)
        except (IOError, OSError) as e:
            print("could not look: %s: %s" % (path, e), file=sys.stderr)
            return 2
        for address, (label, expected) in sorted(PINS.items(), key=lambda kv: kv[1][0]):
            entry = hk.lookup(address)
            key = entry.get(PINNED_KEY_TYPE) if entry else None
            if key is None:
                print("%-8s %-16s absent from %s" % (label, address, path))
                continue
            problem = check(address, PINNED_KEY_TYPE, key.asbytes(), address)
            if problem is None:
                print("%-8s %-16s match %s" % (label, address, expected))
            else:
                print("%s file=%s" % (problem, path))
                mismatches += 1
    return 1 if mismatches else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--print-pins"]:
        for address, (label, fp) in sorted(PINS.items(), key=lambda kv: kv[1][0]):
            print("%-8s %-16s %s %s" % (label, address, PINNED_KEY_TYPE, fp))
        return 0
    if argv[:1] == ["--check-known-hosts"]:
        paths = argv[1:] or [os.path.expanduser("~/.ssh/known_hosts")]
        return check_known_hosts(paths)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
