"""The public netcode and FastDL pages say what the fleet config says.

Both pages are served as-is from the data server, so a wrong figure here is a
wrong figure in front of players. These checks tie the netcode page's rewind
ceiling to the online config example, keep the cvars ReHLDS does not register
off the page, and keep the retired support host and hand-counted sizes out.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NETCODE = ROOT / "sites" / "netcode" / "index.html"
FASTDL = ROOT / "sites" / "fastdl" / "index.html"
ONLINE_CFG = ROOT / "config" / "online" / "dodserver.cfg.example"
PAGES = [NETCODE, FASTDL]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _cfg_value(name: str) -> str:
    m = re.search(r"^%s\s+(\S+)" % re.escape(name), _text(ONLINE_CFG), re.M)
    assert m, "%s not in %s" % (name, ONLINE_CFG)
    return m.group(1)


def test_netcode_page_states_the_configured_rewind_ceiling():
    page = _text(NETCODE)
    ceiling = _cfg_value("sv_maxunlag")
    ms = int(round(float(ceiling) * 1000))
    assert "<td>1 / %s</td>" % ceiling in page
    assert "max %d ms rewind" % ms in page
    assert "up to %d&nbsp;ms" % ms in page
    stated = re.findall(r"(?:\(up to|works to|max) (\d+)(?:&nbsp;| )ms", page)
    assert stated and {int(n) for n in stated} == {ms}, stated


@pytest.mark.parametrize("cvar", ["sv_maxcmdrate", "sv_mincmdrate"])
def test_cvars_the_engine_lacks_are_not_listed(cvar):
    assert "INERT" in _text(ONLINE_CFG).split(cvar, 1)[1].splitlines()[0]
    assert cvar not in _text(NETCODE)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.parent.name)
def test_support_links_point_at_the_league_site(page):
    html = _text(page)
    assert "support.ktpdod.com" not in html
    assert 'href="https://ktpleague.gg/support"' in html
    assert 'href="https://ktpleague.gg/tickets/new"' in html


def test_fastdl_page_carries_no_hand_counted_sizes():
    html = _text(FASTDL)
    assert not re.search(r"\d+(?:\.\d+)?\s*[GMK]B<", html)
    assert not re.search(r"\d+\s+demos<", html)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.parent.name)
def test_no_hltv_delay_figure(page):
    html = _text(page)
    assert not re.search(r"hltv[^<]{0,120}delay|delay[^<]{0,120}hltv", html, re.I)
