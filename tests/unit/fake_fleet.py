"""A fake fleet for the push-path tests: paramiko replaced by local directories.

Every host is a directory under a pytest tmp_path, laid out like the real one
(`<root>/<host>/home/dodserver/dod-<port>/serverfiles/...`). SFTP calls copy
files; `exec_command` runs the real shell command through bash after rewriting
`/home/dodserver` and `~/` to the host's directory, so md5sum, globbing, mv and
rm behave as they do on a game host. Nothing here opens a socket.

Faults are injected per (host, port, basename):
  * "raise"    -- the upload raises before writing anything
  * "truncate" -- half the bytes land, then the upload raises (a dropped link)
  * "corrupt"  -- the upload completes with one byte flipped (md5 mismatch)
and per host: `down` refuses the connection, `exec_down` makes every command raise,
`exec_fail_if(hk, cmd)` makes one kind of command raise, and
`exec_lose_reply_if(hk, cmd)` runs it and then raises (the reply was lost).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import types
from pathlib import Path

USER = "dodserver"
_PORT_RE = re.compile(r"/dod-(\d+)/")


def _bash():
    return os.environ.get("KTP_TEST_BASH", "bash")


def _artifact_name(remote: str) -> str:
    base = os.path.basename(remote)
    for suffix in (".new.partial", ".new"):
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return base


class _Stream:
    def __init__(self, data: bytes):
        self._data = data

    def read(self):
        return self._data


class FakeFleet:
    def __init__(self, root: Path, servers: dict):
        self.root = Path(root)
        self.servers = servers
        self.by_ip = {info["host"]: hk for hk, info in servers.items()}
        self.down: set[str] = set()
        self.exec_down: set[str] = set()
        self.exec_fail_if = None   # callable(hk, cmd) -> bool: that one command raises
        self.exec_lose_reply_if = None   # callable(hk, cmd) -> bool: runs, then raises
        self.exec_before = None   # callable(hk, cmd): runs first, e.g. to change a file underneath
        self.put_faults: dict[tuple[str, int, str], str] = {}
        self.exec_log: list[tuple[str, str]] = []
        self.puts: list[tuple[str, str]] = []
        for hk, info in servers.items():
            for p in info.get("ports", []):
                for d in ("serverfiles/dod/addons/ktpamx/dlls",
                          "serverfiles/dod/addons/ktpamx/modules",
                          "serverfiles/dod/addons/ktpamx/plugins"):
                    (self.instance(hk, p) / d).mkdir(parents=True, exist_ok=True)

    # -- layout -------------------------------------------------------------
    def home(self, hk: str) -> Path:
        return self.root / hk / "home" / USER

    def instance(self, hk: str, port: int) -> Path:
        return self.home(hk) / f"dod-{port}"

    def local(self, hk: str, remote: str) -> Path:
        prefix = f"/home/{USER}/"
        assert remote.startswith(prefix), remote
        return self.home(hk) / remote[len(prefix):]

    def write(self, hk, port, rel, data: bytes) -> Path:
        p = self.instance(hk, port) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def files(self, hk, port, pattern="**/*") -> list[str]:
        base = self.instance(hk, port)
        return sorted(str(p.relative_to(base)).replace("\\", "/")
                      for p in base.glob(pattern) if p.is_file())

    def all_files(self, suffix: str) -> list[str]:
        out = []
        for hk, info in self.servers.items():
            for p in info.get("ports", []):
                out += [f"{hk}:{p}:{f}" for f in self.files(hk, p) if f.endswith(suffix)]
        return out

    # -- paramiko replacement -----------------------------------------------
    def rewrite(self, hk: str, cmd: str) -> str:
        home = self.home(hk).as_posix()
        return (cmd.replace(f"/home/{USER}", home).replace("~/", home + "/")
                .replace('"$HOME/', f'"{home}/'))

    def run(self, hk: str, cmd: str) -> bytes:
        self.exec_log.append((hk, cmd))
        if self.exec_before:
            self.exec_before(hk, cmd)
        if hk in self.exec_down or (self.exec_fail_if and self.exec_fail_if(hk, cmd)):
            raise OSError(f"fake: exec on {hk} refused")
        r = subprocess.run([_bash(), "-c", self.rewrite(hk, cmd)], capture_output=True,
                           timeout=120)
        if self.exec_lose_reply_if and self.exec_lose_reply_if(hk, cmd):
            raise OSError(f"fake: reply from {hk} lost after the command ran")
        return r.stdout

    def _put(self, hk, local, remote):
        dst = self.local(hk, remote)
        m = _PORT_RE.search(remote)
        key = (hk, int(m.group(1)) if m else 0, _artifact_name(remote))
        fault = self.put_faults.get(key)
        self.puts.append((hk, remote))
        if fault == "raise":
            raise OSError("fake: upload refused")
        data = Path(local).read_bytes()
        dst.parent.mkdir(parents=True, exist_ok=True)
        if fault == "truncate":
            dst.write_bytes(data[: len(data) // 2])
            raise OSError("fake: connection dropped mid-upload")
        if fault == "corrupt":
            data = data[:-1] + bytes([data[-1] ^ 0xFF])
        dst.write_bytes(data)

    def client_class(self):
        fleet = self

        class FakeSFTP:
            def __init__(self, hk):
                self.hk = hk

            def put(self, local, remote):
                fleet._put(self.hk, local, remote)

            def get(self, remote, local):
                shutil.copyfile(fleet.local(self.hk, remote), local)

            def getfo(self, remote, fh):
                fh.write(fleet.local(self.hk, remote).read_bytes())

            def close(self):
                pass

        class FakeSSHClient:
            def __init__(self):
                self.hk = None

            def set_missing_host_key_policy(self, _policy):
                pass

            def connect(self, host, username=None, timeout=None, **_kw):
                hk = fleet.by_ip.get(host)
                if hk is None or hk in fleet.down:
                    raise OSError(f"fake: cannot reach {host}")
                self.hk = hk

            def open_sftp(self):
                return FakeSFTP(self.hk)

            def exec_command(self, cmd, timeout=None):
                out = fleet.run(self.hk, cmd)
                return None, _Stream(out), _Stream(b"")

            def close(self):
                pass

        return FakeSSHClient

    def install(self, monkeypatch, *modules):
        """Point each module's `paramiko` (and the importable one) at this fleet."""
        fake = types.SimpleNamespace(SSHClient=self.client_class(), AutoAddPolicy=lambda: None)
        for mod in modules:
            monkeypatch.setattr(mod, "paramiko", fake, raising=False)
        import sys
        monkeypatch.setitem(sys.modules, "paramiko", fake)
        monkeypatch.setenv("KTP_FLEET_SSH_PASSWORD", "fake-not-a-secret")
        monkeypatch.delenv("KTP_FLEET_SSH_KEY", raising=False)
        return fake
