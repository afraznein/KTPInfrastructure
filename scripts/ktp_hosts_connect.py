"""Connect to a host listed in the project's ktp_hosts.py, checking its host key.

`ktp_hosts.py` lives outside this repo and holds the addresses and credentials.
This takes only its SERVERS table and makes the connection here, so the pinned
host-key policy every other caller uses applies to these ones too.

KTP_HOSTS_DIR names the directory holding ktp_hosts.py, as in run-fleet-script.py.
Unset, it is the directory above this checkout; from a worktree elsewhere, set it.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ktp_hostkeys import pinned_host_key_policy  # noqa: E402


def hosts_dir() -> str:
    override = os.environ.get("KTP_HOSTS_DIR", "").strip()
    if override:
        return os.path.abspath(os.path.expanduser(override))
    checkout = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.dirname(checkout)


def load():
    """The ktp_hosts module, or an ImportError that names what to set."""
    where = hosts_dir()
    if where not in sys.path:
        sys.path.insert(0, where)
    try:
        import ktp_hosts
    except ImportError as exc:
        raise ImportError("cannot import ktp_hosts from %s (%s); set KTP_HOSTS_DIR to the "
                          "directory that holds it" % (where, exc)) from exc
    return ktp_hosts


def connect(name: str, timeout: int = 30):
    """An SSHClient connected to SERVERS[name], or an exception. Never an unchecked host."""
    import paramiko
    entry = load().SERVERS[name]
    # One credential, no agent or ~/.ssh fallback: a retired one must fail here
    # rather than keep working through some other key this machine holds.
    if entry.get("key"):
        auth = {"key_filename": os.path.expanduser(entry["key"])}
    elif entry.get("password"):
        auth = {"password": entry["password"]}
    else:
        raise RuntimeError("ktp_hosts.SERVERS[%r] has neither a key nor a password" % name)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(pinned_host_key_policy())
    client.connect(entry["host"], username=entry["user"], timeout=timeout,
                   allow_agent=False, look_for_keys=False, **auth)
    return client
