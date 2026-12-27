"""A rostered captain reaches their team's management page from the header and
from their team page, whatever the team's approval state; nobody else is shown
the link. The static edition pages carry the same link, hidden until their
session script finds a captain. Ids are synthetic."""
import re

import pytest

from app.templating import templates
from conftest import sign_in
from test_header_parity import STATIC_PAGES, dist, header, shape  # noqa: F401  (fixture)
from test_match_views import CAPTAIN, PLAYER, STRANGER, event  # noqa: F401  (fixture)
import test_team_registration as reg_t
from test_team_registration import cfg, sdb  # noqa: F401  (fixtures)


def manage(html):
    return re.findall(r'<a id="nav-manage" href="([^"]*)"[^>]*>Manage team</a>', header(html))


def test_a_rostered_captain_has_manage_team_in_the_header(client, event):
    sign_in(client, CAPTAIN)
    for path in ("/rules", "/schedule", "/team/101"):
        assert manage(client.get(path).text) == ["http://testserver/register"], path


def test_a_rostered_player_has_my_team_and_no_register_button(client, event, monkeypatch):
    monkeypatch.setitem(templates.env.globals, "event_phase", lambda: "register")
    sign_in(client, STRANGER)
    assert "Register a team</a>" in header(client.get("/rules").text)      # control: no team
    sign_in(client, PLAYER)
    html = header(client.get("/rules").text)
    assert re.search(r'<a id="nav-manage" href="[^"]*/register">My team</a>', html)
    assert "Register a team</a>" not in html
    monkeypatch.setitem(templates.env.globals, "event_phase", lambda: "event")
    assert "nav-manage" not in header(client.get("/rules").text)           # its place is taken again


@pytest.mark.parametrize("who", [None, STRANGER])
def test_nobody_without_a_team_has_it(client, event, who):
    if who:
        sign_in(client, who)
    html = client.get("/rules").text
    assert 'class="site-nav"' in html                      # control: the header rendered
    assert "nav-manage" not in header(html)


def test_the_register_page_marks_it_current_once_the_team_exists(client, sdb, cfg):
    reg_t.sign_in(client, reg_t.CAPTAIN, "cap")
    assert "nav-manage" not in header(client.get("/register").text)     # no team yet
    assert reg_t.register(client).status_code == 303
    html = client.get("/register").text
    assert re.search(r'id="nav-manage" href="[^"]*/register" class="on" aria-current="page"', html)


@pytest.mark.parametrize("eid", list(STATIC_PAGES))
def test_static_pages_carry_it_hidden_and_paint_it_for_a_roster(dist, eid):
    html = (dist / STATIC_PAGES[eid]).read_text(encoding="utf-8")
    assert '<a id="nav-manage" href="/register" hidden>Manage team</a>' in header(html)
    assert "nav-manage" not in [r[3] for r in shape(html)]  # hidden from a signed-out visitor
    assert '$("nav-manage").hidden = !(team && (s.is_captain || reg));' in html
    assert 's.is_captain ? "Manage team" : "My team"' in html


def test_the_team_page_offers_its_captain_the_manage_link(client, event):
    sign_in(client, CAPTAIN)
    page = client.get("/team/101").text
    body = page.split("</nav>", 1)[1]
    assert "Manage team</a>: roster, invite links and team details." in body


@pytest.mark.parametrize("who,path", [(PLAYER, "/team/101"), (CAPTAIN, "/team/105"), (None, "/team/101")])
def test_nobody_else_gets_it_on_a_team_page(client, event, who, path):
    if who:
        sign_in(client, who)
    page = client.get(path)
    assert page.status_code == 200
    assert "roster, invite links and team details" not in page.text
