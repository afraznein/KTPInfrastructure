"""Where the game fleet lives: each host's address and the instance ports it runs.

Scripts import this instead of restating the fleet, so a host that runs fewer
instances than the others is written down in one place.

Topology only. Credentials stay in the operator's ktp_hosts.py and are never
added here: this repo is public.
"""

from __future__ import annotations

from typing import NamedTuple

GAME_USER = "dodserver"

INSTANCE_PORTS = (27015, 27016, 27017, 27018, 27019)

DATA_SERVER_IP = "74.91.112.242"


class GameHost(NamedTuple):
    key: str          # the ktp_hosts / CLI name, e.g. "newyork"
    alias: str        # fleet alias prefix: NY1..NY5
    city: str
    ip: str
    ports: tuple
    description: str


GAME_HOSTS = (
    GameHost("atlanta", "ATL", "Atlanta", "74.91.121.9", INSTANCE_PORTS, "Atlanta Baremetal"),
    GameHost("dallas", "DAL", "Dallas", "74.91.126.55", INSTANCE_PORTS, "Dallas Baremetal"),
    GameHost("denver", "DEN", "Denver", "66.163.114.109", INSTANCE_PORTS, "Denver Baremetal"),
    GameHost("newyork", "NY", "New York", "74.91.123.64", INSTANCE_PORTS, "New York Baremetal"),
    # 27019 was deleted, not paused: a .new staged there would never swap in.
    GameHost("chicago", "CHI", "Chicago", "172.238.176.101", INSTANCE_PORTS[:4], "Chicago VPS"),
)


def host(key: str) -> GameHost:
    """The game host named `key` ("atlanta"); KeyError for anything else."""
    for h in GAME_HOSTS:
        if h.key == key:
            return h
    raise KeyError(key)


def instances() -> list:
    """Every (ip, port) the fleet runs, host order then port order."""
    return [(h.ip, p) for h in GAME_HOSTS for p in h.ports]


def instance_label(alias: str, port: int) -> str:
    """ATL1 for ("ATL", 27015)."""
    return f"{alias}{port - INSTANCE_PORTS[0] + 1}"
