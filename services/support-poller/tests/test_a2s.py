"""A2S parse tests.

REAL_DALLAS / REAL_CHICAGO are verbatim captures taken from the live fleet on
2026-08-05 via the data server. A hand-built fixture would only prove the parser
agrees with my idea of the format; these prove it agrees with the servers.
"""

import socket
import types

import pytest

from app import a2s
from app.a2s import A2SError, ServerInfo, parse_info

REAL_DALLAS = (
    b"\xff\xff\xff\xffI0KTP - Dallas 1\x00dod_railroad2_s9a\x00dod\x00"
    b"Day of Defeat\x00\x1e\x00\x01\r\x00dl\x01\x011.1.2.6/Stdio\x00"
)
REAL_CHICAGO = (
    b"\xff\xff\xff\xffI0KTP - Chicago 1\x00dod_railroad2_s9a\x00dod\x00"
    b"Day of Defeat\x00\x1e\x00\x01\r\x00dl\x01\x011.1.2.6/Stdio"
)


def test_parses_a_real_reply():
    info = parse_info(REAL_DALLAS)
    assert info.hostname == "KTP - Dallas 1"
    assert info.map == "dod_railroad2_s9a"
    assert (info.players, info.max_players, info.bots) == (1, 13, 0)


def test_parses_a_reply_with_no_trailing_null():
    # Chicago's capture ends without the final terminator; the fields we read
    # all precede the version string, so this must still parse.
    assert parse_info(REAL_CHICAGO).hostname == "KTP - Chicago 1"


def test_humans_discounts_bots():
    assert ServerInfo("x", "y", 8, 16, 2).humans == 6
    assert ServerInfo("x", "y", 0, 16, 0).humans == 0
    assert ServerInfo("x", "y", 1, 16, 3).humans == 0   # never negative


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"\xff\xff\xff\xff",
        b"\x01\x02\x03\x04I0name\x00",                       # bad magic
        b"\xff\xff\xff\xffm0legacy\x00",                     # unsupported type
        b"\xff\xff\xff\xffI0unterminated",                   # no null
        b"\xff\xff\xff\xffI0n\x00m\x00f\x00g\x00\x1e",       # truncated mid-struct
    ],
)
def test_malformed_replies_raise_a2serror_not_something_else(bad):
    # The poller catches A2SError to mark a host down; any other exception type
    # would escape and kill the whole poll run, taking all 24 with it.
    with pytest.raises(A2SError):
        parse_info(bad)


SERVER = ("203.0.113.10", 27015)
SPOOF = ("198.51.100.7", 27015)
CHALLENGE = b"\xff\xff\xff\xffA\x01\x02\x03\x04"


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class _FakeSocket:
    """Plays back (data, source) datagrams; each read costs `step` seconds."""

    def __init__(self, clock, replies, step=0.1):
        self.clock, self.step = clock, step
        self.replies = replies if callable(replies) else list(replies)
        self.sent, self.timeouts, self.reads = [], [], 0

    def settimeout(self, t):
        self.timeouts.append(t)

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recvfrom(self, _n):
        self.reads += 1
        assert self.reads < 1000, "read loop never gave up"
        self.clock.now += self.step
        if callable(self.replies):
            return self.replies()
        if not self.replies:
            raise socket.timeout("timed out")
        return self.replies.pop(0)

    def close(self):
        pass


@pytest.fixture
def fake_net(monkeypatch):
    clock = _Clock()
    made = []

    def install(replies, step=0.1):
        def factory(*_a, **_k):
            s = _FakeSocket(clock, replies, step)
            made.append(s)
            return s

        monkeypatch.setattr(a2s.socket, "socket", factory)
        monkeypatch.setattr(a2s, "time", types.SimpleNamespace(monotonic=clock.monotonic))
        return made

    return install


def _players_reply(*names):
    body = b"".join(bytes([i]) + n.encode() + b"\x00" + b"\x00" * 8 for i, n in enumerate(names))
    return b"\xff\xff\xff\xffD" + bytes([len(names)]) + body


def test_info_ignores_a_spoofed_datagram_before_the_real_reply(fake_net):
    made = fake_net([(REAL_DALLAS.replace(b"Dallas", b"Spoofd"), SPOOF), (REAL_DALLAS, SERVER)])
    assert a2s.query(*SERVER).hostname == "KTP - Dallas 1"
    assert made[0].reads == 2


def test_spoofed_challenge_is_not_answered(fake_net):
    made = fake_net([
        (b"\xff\xff\xff\xffA\x09\x09\x09\x09", SPOOF),
        (CHALLENGE, SERVER),
        (_players_reply("bogus"), SPOOF),
        (_players_reply("KTP - Dallas 1 - HLTV", "alice"), SERVER),
    ])
    assert a2s.query_players(*SERVER) == ["KTP - Dallas 1 - HLTV", "alice"]
    assert made[0].sent[1] == (b"\xff\xff\xff\xffU\x01\x02\x03\x04", SERVER)


def test_only_spoofed_datagrams_time_out_within_the_original_budget(fake_net):
    made = fake_net(lambda: (REAL_DALLAS, SPOOF), step=0.5)
    with pytest.raises(A2SError, match="timeout"):
        a2s.query(*SERVER, timeout=2.5)
    # Each read may only wait for what is left of the budget, never a fresh one.
    assert made[0].timeouts == pytest.approx([2.5, 2.0, 1.5, 1.0, 0.5])


def test_only_spoofed_player_datagrams_time_out(fake_net):
    fake_net(lambda: (_players_reply("x"), SPOOF), step=0.5)
    with pytest.raises(A2SError, match="timeout"):
        a2s.query_players(*SERVER, timeout=2.5)


def test_same_host_other_port_is_not_the_server(fake_net):
    made = fake_net([(REAL_DALLAS, (SERVER[0], 27016)), (REAL_DALLAS, SERVER)])
    a2s.query(*SERVER)
    assert made[0].reads == 2


@pytest.mark.parametrize("name", ["hltvfan", "HLTV", "xX_HLTV_Xx", "HLTV - alice", "KTP - HLTV fan"])
def test_hltv_in_a_player_name_is_still_a_human(name):
    assert not a2s.is_hltv(name)
    assert a2s.count_humans([name, "KTP - Dallas 1 - HLTV"]) == 1


@pytest.mark.parametrize("name", ["KTP - Dallas 1 - HLTV", "KTP - Dallas 1 - hltv", "KTP - Chicago 4 - HLTV "])
def test_the_proxy_is_not_counted(name):
    assert a2s.is_hltv(name)
    assert a2s.count_humans([name, "alice", "bob"]) == 2
    assert a2s.count_hltv([name, "alice"]) == 1
