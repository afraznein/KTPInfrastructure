"""The staff sidebar keeps two kinds of link apart. A link that stays inside the
staff shell looks as it always did; a link to a public page, which drops the
sidebar, sits under "Public pages" at the bottom with an arrow and says so to a
screen reader. Each link is followed, so the sorting is measured, not declared."""
import re

import pytest

from app import auth, seeding
from conftest import sign_in

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import NEW, edition, sdb  # noqa: F401  (fixtures)
from test_event_pages_held import map_ballots  # noqa: F401  (fixture)
from test_event_staff_shell import STAFF, drawn  # noqa: F401  (fixture)
from test_admin_redesign import STAFF as ADMIN_REDESIGN_STAFF, perm  # noqa: F401  (fixture)

PUBLIC = ["Schedule", "Playoffs", "Map-skip poll", "Watch page", "Awards", "Photos"]


@pytest.fixture
def staff(client, monkeypatch):
    monkeypatch.setattr(auth, "is_admin", lambda request: True)
    monkeypatch.setattr(auth, "is_master_admin", lambda request: True, raising=False)
    monkeypatch.setattr(auth, "current_identity", lambda request: None)
    sign_in(client, STAFF)


def _side(html):
    start = html.index('<nav class="staffnav"')
    return html[start:html.index("</nav>", start)]


def _links(side):
    """(href path, label, is_public) for every link in the sidebar."""
    out = []
    for attrs, inner in re.findall(r"<a ([^>]*)>(.*?)</a>", side, re.S):
        href = re.search(r'href="http://testserver([^"]*)"', attrs).group(1)
        label = re.sub(r"<[^>]+>|&#8599;", "", inner).strip()
        out.append((href, label, 'class="staff-out"' in attrs))
    return out


def test_public_links_are_grouped_last_and_marked(client, drawn, staff):
    side = _side(client.get("/checkin").text)
    groups = re.findall(r'<span class="tag">([^<]+)</span>', side)
    assert groups[-1] == "Public pages"
    tail = side[side.index('<span class="tag">Public pages</span>'):]
    assert [label for _, label, out in _links(tail)] == PUBLIC
    assert all(out for _, _, out in _links(tail))
    for label in PUBLIC:
        assert re.search(rf'aria-label="{re.escape(label)} \(opens the public page\)" title="Opens the public page">'
                         rf'{re.escape(label)}<span class="staff-out-icon" aria-hidden="true">&#8599;</span></a>',
                         tail), label
    head = side[:side.index('<span class="tag">Public pages</span>')]
    assert "staff-out" not in head and "&#8599;" not in head
    assert len(_links(head)) > 10  # control: the staff links rendered


def test_every_link_lands_where_its_look_says(client, perm):
    """A plain link opens inside the shell; an arrowed one opens a page without it.
    Read against an empty stand-in DB as signed-in staff, so every page renders."""
    perm.staff_ids.append(ADMIN_REDESIGN_STAFF)
    sign_in(client, ADMIN_REDESIGN_STAFF)
    links = _links(_side(client.get("/admin").text))
    assert sum(out for *_, out in links) == len(PUBLIC)
    for href, label, out in links:
        r = client.get(href)
        assert r.status_code == 200, (href, r.status_code)
        assert 'data-base="property"' in r.text  # control: a real page, not an error body
        assert ('class="staff-shell"' in r.text) is (not out), (label, href)
