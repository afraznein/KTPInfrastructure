"""Season archive folders in scripts/ktp-fastdl-indexes.py.

A past season's official demos move from demos/<SRV>/ktp/ into demos/S<n>-ARCHIVE/<SRV>/ktp/.
Treated as a server, an archive rendered its servers as empty "match types" and none of its
demos reached the archive search or players.html. These run the generator end to end against
a temp tree holding a live server, an S9-ARCHIVE and an S10-ARCHIVE, with the fake mysql client
from the player-lookup suite standing in for hlstatsx.
"""
from __future__ import annotations

import json
import re

import pytest

from tests.unit.test_fastdl_indexes_player_lookup import (  # noqa: F401  (pytestmark is used)
    ROWS, Site, archive_index_entries, player_data, pytestmark)

S9 = {"S9-ARCHIVE/ATL1/ktp": ["ktp_1772417802-ATL1_h1-2603012116-dod_anzio.dem",
                             "ktp_1772417802-ATL1_h2-2603012141-dod_anzio.dem"],
      "S9-ARCHIVE/DAL2/draft": ["draft_1771000000-DAL2_h1-2602132116-dod_avalanche.dem"]}
S10 = {"S10-ARCHIVE/NY1/ktp": ["ktp_1780000000-NY1_h1-2605282101-dod_saints2_b5e.dem"],
       "S10-ARCHIVE/CHI3/ktp": ["ktp_1781000000-CHI3_h1-2606092101-dod_railyard_s9c.dem"]}
LAN = {"LAN-PHILLY2026/day1": ["lan_1785000000-LAN1_h1-2607252101-dod_anzio.dem"]}

DELTA, ECHO = "0:11111111", "1:22222222"
ARCHIVE_ROWS = ROWS + [("1772417802-ATL1", DELTA, "delta"),
                       ("1780000000-NY1", DELTA, "delta"),
                       ("1780000000-NY1", ECHO, "echo")]


def add(site: Site, tree: dict, noprune=True):
    for sub, names in tree.items():
        d = site.demos / sub
        d.mkdir(parents=True, exist_ok=True)
        for n in names:
            (d / n).write_bytes(b"x" * 2048)
        if noprune:
            (site.demos / sub.split("/")[0] / ".noprune").touch()


@pytest.fixture
def archived(tmp_path):
    site = Site(tmp_path / "site")
    add(site, S9)
    add(site, S10)
    add(site, LAN, noprune=False)
    return site


def text(site, rel):
    return (site.demos / rel).read_text(encoding="utf-8")


def ok(proc):
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "WARNING" not in proc.stdout, proc.stdout


def test_archive_gets_an_index_listing_its_servers(archived):
    ok(archived.run(rows=ARCHIVE_ROWS))
    page = text(archived, "S10-ARCHIVE/index.html")
    assert "Season 10" in page and "Kept permanently" in page
    assert 'href="NY1/"' in page and 'href="CHI3/"' in page
    # The bug: servers rendered as match types with no demos in them.
    assert "0 demos" not in page and "kept 90 days" not in page


def test_server_and_type_pages_sit_one_level_deeper(archived):
    ok(archived.run(rows=ARCHIVE_ROWS))
    server = text(archived, "S9-ARCHIVE/DAL2/index.html")
    assert 'href="draft/"' in server and "kept permanently" in server
    assert "kept 180 days" not in server
    typ = text(archived, "S9-ARCHIVE/DAL2/draft/index.html")
    assert "draft_1771000000-DAL2_h1-2602132116-dod_avalanche.dem" in typ
    assert "Kept permanently as part of the Season 9 archive." in typ
    assert "then deleted" not in typ
    assert '<a href="/demos/S9-ARCHIVE/">S9-ARCHIVE</a>' in typ
    assert '<a href="/demos/S9-ARCHIVE/DAL2/">DAL2</a>' in typ


def test_demos_index_lists_archives_newest_season_first(archived):
    ok(archived.run(rows=ARCHIVE_ROWS))
    page = text(archived, "index.html")
    section = page[page.index("<h2>Season archives</h2>"):]
    assert section.index('href="S10-ARCHIVE/"') < section.index('href="S9-ARCHIVE/"')
    assert page.count('href="S10-ARCHIVE/"') == 1, "an archive must not also render as a server"
    assert "<h2>Other</h2>" not in page
    assert "kept permanently" in section


def test_archived_demos_join_the_global_search(archived):
    ok(archived.run(rows=ARCHIVE_ROWS))
    hrefs = archive_index_entries(archived)
    for tree in (S9, S10):
        for sub, names in tree.items():
            for n in names:
                assert "/demos/%s/%s" % (sub, n) in hrefs
    raw = re.search(r'<script id="gsdata" type="application/json">(.*?)</script>',
                    text(archived, "index.html"), re.S).group(1)
    s10 = [e for e in json.loads(raw) if "/S10-ARCHIVE/" in e[1]]
    assert s10 and all("s10" in e[0].split() and "archive" in e[0].split() for e in s10)


def test_players_page_links_archived_demos_at_their_archive_path(archived):
    ok(archived.run(rows=ARCHIVE_ROWS))
    players, demos = player_data(archived)
    delta = [demos[i][0] for i in players["STEAM_0:" + DELTA][5]]
    assert delta == [
        "/demos/S10-ARCHIVE/NY1/ktp/ktp_1780000000-NY1_h1-2605282101-dod_saints2_b5e.dem",
        "/demos/S9-ARCHIVE/ATL1/ktp/ktp_1772417802-ATL1_h2-2603012141-dod_anzio.dem",
        "/demos/S9-ARCHIVE/ATL1/ktp/ktp_1772417802-ATL1_h1-2603012116-dod_anzio.dem",
    ]
    assert not any(re.match(r"/demos/(ATL1|NY1)/ktp/ktp_17(72|80)", d[0]) for d in demos), \
        "an archived demo must never be linked at its pre-archive path"
    echo = [demos[i][0] for i in players["STEAM_0:" + ECHO][5]]
    assert echo == ["/demos/S10-ARCHIVE/NY1/ktp/ktp_1780000000-NY1_h1-2605282101-dod_saints2_b5e.dem"]


def test_lan_event_stays_skipped(archived):
    ok(archived.run(rows=ARCHIVE_ROWS))
    assert not (archived.demos / "LAN-PHILLY2026" / "index.html").exists()
    assert not (archived.demos / "LAN-PHILLY2026" / "day1" / "index.html").exists()
    assert not any("LAN-PHILLY2026" in h for h in archive_index_entries(archived))


def demo_pages(site):
    # /dod is left out: its first run publishes the overview pack, which the second then lists.
    return {k: v for k, v in site.pages().items() if k.startswith("demos/")}


def test_two_runs_write_identical_pages(archived):
    ok(archived.run(rows=ARCHIVE_ROWS))
    first = demo_pages(archived)
    assert any(k.startswith("demos/S10-ARCHIVE/") for k in first)
    ok(archived.run(rows=ARCHIVE_ROWS))
    assert demo_pages(archived) == first


def test_archives_leave_live_server_pages_byte_identical(tmp_path, archived):
    plain = Site(tmp_path / "plain")
    ok(plain.run(rows=ARCHIVE_ROWS))
    ok(archived.run(rows=ARCHIVE_ROWS))
    before, after = plain.pages(), archived.pages()
    live = [k for k in before if re.match(r"demos/(ATL\d|NY\d)/", k)]
    assert live
    for k in live:
        assert after[k] == before[k], k
