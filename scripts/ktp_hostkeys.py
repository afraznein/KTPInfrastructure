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
presented key and hashes it; a full public key would only be needed to seed an
OpenSSH known_hosts file, which is what ``--check-known-hosts`` is for.

MODES

  warn    (the default in this release) a mismatch or an unpinned host prints a
          greppable line to stderr and the connection proceeds.
  reject  the same line, then the connection is refused with HostKeyRejected.

``KTP_HOSTKEY_MODE`` overrides the default. Any value other than ``warn`` or
``reject`` is treated as ``reject``: a typo must not quietly mean "accept".

Every line starts with ``KTP_HOSTKEY_MISMATCH`` or ``KTP_HOSTKEY_UNKNOWN`` and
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

DEFAULT_MODE = "warn"
MODE_ENV = "KTP_HOSTKEY_MODE"
TOKEN_MISMATCH = "KTP_HOSTKEY_MISMATCH"
TOKEN_UNKNOWN = "KTP_HOSTKEY_UNKNOWN"


class HostKeyRejected(_RejectBase):
    """Raised from inside SSHClient.connect when reject mode refuses a host key."""


def mode() -> str:
    raw = os.environ.get(MODE_ENV, "").strip().lower()
    if not raw:
        return DEFAULT_MODE
    return raw if raw in ("warn", "reject") else "reject"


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
        self._mode = mode_override or mode()
        self._stream = stream

    def missing_host_key(self, client, hostname, key):
        address = _peer_address(client, hostname)
        problem = check(address, key.get_name(), key.asbytes(), hostname)
        if problem is None:
            return
        action = "refused" if self._mode == "reject" else "connected-anyway"
        line = "%s mode=%s action=%s" % (problem, self._mode, action)
        stream = self._stream or sys.stderr
        print(line, file=stream, flush=True)
        if self._mode == "reject":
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
