"""RconClient against a scripted loopback UDP server: the echoed end marker
closes the drain without waiting out the idle gap, and every reply packet sent
before it is still collected."""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smoke.rcon import RconAuthError, RconClient  # noqa: E402

PREFIX = b"\xff\xff\xff\xff"


def _print(text: str) -> bytes:
    return PREFIX + b"l" + text.encode() + b"\x00"


class _FakeServer:
    """Answers challenges, replies to each rcon with `replies`, and echoes
    `echo` commands unless told to ignore them. Records every command."""

    def __init__(self, replies, *, password="pw", answer_echo=True):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.replies = replies
        self.password = password
        self.answer_echo = answer_echo
        self.commands: list[str] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(2)
        self.sock.close()

    def _run(self):
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            body = data[4:].rstrip(b"\x00\n").decode()
            if body == "challenge rcon":
                self.sock.sendto(PREFIX + b"challenge rcon 12345\n\x00", addr)
                continue
            _, challenge, quoted_pw, command = body.split(" ", 3)
            self.commands.append(command)
            if quoted_pw.strip('"') != self.password:
                self.sock.sendto(_print("Bad rcon_password.\n"), addr)
            elif command.startswith("echo "):
                if self.answer_echo:
                    self.sock.sendto(_print("L 00:00: [audit] RCON: echo\n"
                                            + command[5:] + " \n"), addr)
            else:
                for text in self.replies:
                    self.sock.sendto(_print(text), addr)


def test_marker_ends_the_drain_and_keeps_every_reply_packet():
    with _FakeServer(["first ", "second ", "third"]) as srv:
        client = RconClient("127.0.0.1", srv.port, "pw", drain_timeout=2.0)
        start = time.monotonic()
        out = client.execute("status")
        elapsed = time.monotonic() - start
    assert out == "first second third"
    assert elapsed < 1.0, f"drain waited out the idle gap ({elapsed:.2f}s)"
    assert srv.commands[0] == "status"
    assert srv.commands[1].startswith("echo ktp_rcon_end_")


def test_unanswered_marker_falls_back_to_the_idle_gap():
    with _FakeServer(["only"], answer_echo=False) as srv:
        client = RconClient("127.0.0.1", srv.port, "pw", drain_timeout=0.3)
        start = time.monotonic()
        out = client.execute("quit")
        elapsed = time.monotonic() - start
    assert out == "only"
    assert elapsed >= 0.3


def test_a_refused_password_sends_no_marker():
    with _FakeServer(["unused"]) as srv:
        client = RconClient("127.0.0.1", srv.port, "wrong", drain_timeout=0.2)
        with pytest.raises(RconAuthError):
            client.execute("status")
        time.sleep(0.1)
    assert srv.commands == ["status"]


def test_marker_can_be_switched_off():
    with _FakeServer(["a", "b"]) as srv:
        client = RconClient("127.0.0.1", srv.port, "pw", drain_timeout=0.2,
                            end_marker=False)
        assert client.execute("status") == "ab"
    assert srv.commands == ["status"]


def test_marker_defaults_off_for_a_non_loopback_host():
    assert RconClient("192.0.2.1", 27015, "pw")._use_end_marker() is False
    assert RconClient("127.0.0.1", 27015, "pw")._use_end_marker() is True
