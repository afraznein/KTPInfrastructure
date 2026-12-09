"""Every staff route still answers, still refuses anyone who is not staff, and
its pages render on the property base rather than the retired dossier one.

The route list is read from the app, not typed here, so a staff route added
later is held to the same three properties without anyone remembering to."""
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from app import db
from app.main import app
from conftest import sign_in

STAFF = 218890328273321984
PLAYER = 155592212300824576

# Exports answer with a file, not a page, so they carry no base to check.
DOWNLOADS = {"/admin/registration.csv", "/admin/checkin.csv",
             "/admin/identity/aliases.csv", "/admin/identity/aliases.json"}

TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates"
STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def _api_routes(routes):
    # Newer FastAPI wraps each included router instead of copying its routes up.
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from _api_routes(inner.routes)


def _staff_routes():
    out = []
    for r in _api_routes(app.routes):
        if r.path.startswith("/admin"):
            for m in sorted(r.methods - {"HEAD"}):
                out.append((m, r.path, r))
    return out


ROUTES = _staff_routes()
# Detail pages 404 against the empty stand-in DB; the refusal tests still cover them.
NEEDS_ROW = {"/admin/identity/player/{player_id}"}
PAGES = [(m, p) for m, p, _ in ROUTES if m == "GET" and p not in DOWNLOADS | NEEDS_ROW]
WRITES = [(m, p, r) for m, p, r in ROUTES if m != "GET"]


class Permissive:
    """Answers any read with an empty result, and records writes. The refusal
    tests need nothing more, and the page tests need only that a page with no
    data still renders."""

    def __init__(self, staff_ids=()):
        self.staff_ids = list(staff_ids)
        self.writes = []

    def query_all(self, sql, params=None):
        if "FROM lan_admins" in sql:
            return [{"discord_id": i, "label": "staff"} for i in self.staff_ids]
        return []

    def query_one(self, sql, params=None):
        return None

    def execute(self, sql, params=None):
        self.writes.append(sql)
        return 0

    def execute_all(self, statements):
        for sql, _ in statements:
            self.writes.append(sql)
        return 0


@pytest.fixture
def perm(monkeypatch):
    p = Permissive()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(p, fn))
    return p


def _form_for(route):
    """A value for every form field, so a refusal is the auth check answering
    and not the validator rejecting an empty body first."""
    return {f.alias: "1" for f in route.dependant.body_params}


def _concrete(path):
    return re.sub(r"\{[^}]+\}", "1", path)


def test_the_route_list_is_not_empty():
    # control: an import or prefix change that hid the routes would pass every
    # parametrised case below by producing none of them
    assert len(PAGES) >= 6 and len(WRITES) >= 20
    assert ("GET", "/admin") in PAGES


@pytest.mark.parametrize("method,path", [(m, p) for m, p, _ in ROUTES])
def test_anonymous_is_refused(client, perm, method, path):
    route = next(r for m, p, r in ROUTES if m == method and p == path)
    r = client.request(method, _concrete(path), data=_form_for(route) if method != "GET" else None,
                       follow_redirects=False)
    assert r.status_code == 403, (method, path, r.status_code)
    assert perm.writes == []


@pytest.mark.parametrize("method,path", [(m, p) for m, p, _ in ROUTES])
def test_a_signed_in_player_is_refused(client, perm, method, path):
    route = next(r for m, p, r in ROUTES if m == method and p == path)
    sign_in(client, PLAYER)
    r = client.request(method, _concrete(path), data=_form_for(route) if method != "GET" else None,
                       follow_redirects=False)
    assert r.status_code == 403, (method, path, r.status_code)
    assert perm.writes == []


@pytest.mark.parametrize("method,path", PAGES)
def test_staff_page_renders_on_the_property_base(client, perm, method, path):
    perm.staff_ids.append(STAFF)
    sign_in(client, STAFF)
    r = client.get(_concrete(path))
    assert r.status_code == 200, (path, r.status_code)
    assert 'data-base="property"' in r.text
    assert "property.css" in r.text and "site.css" in r.text
    assert "dossier.css" not in r.text and "lan-extra.css" not in r.text
    assert 'data-surface="staff"' in r.text, f"{path}: extend admin_base.html, not base.html"
    assert '<nav class="staffnav"' in r.text
    assert 'class="chapter-title"' in r.text                # control: the page body rendered, not just the frame


@pytest.mark.parametrize("path", sorted(DOWNLOADS))
def test_staff_downloads_still_answer(client, perm, path):
    perm.staff_ids.append(STAFF)
    sign_in(client, STAFF)
    r = client.get(path)
    kind = "application/json" if path.endswith(".json") else "text/csv"
    assert r.status_code == 200 and kind in r.headers["content-type"]


def test_a_public_page_is_on_the_new_base_without_the_staff_bar(client, perm):
    r = client.get("/rules")
    assert r.status_code == 200 and "Rules" in r.text       # control: the page rendered
    assert 'data-base="property"' in r.text and 'data-surface="public"' in r.text
    assert "dossier.css" not in r.text and "staffnav" not in r.text


def test_the_staff_link_shows_only_to_staff(client, perm):
    sign_in(client, PLAYER)
    assert 'class="staff' not in client.get("/rules").text
    perm.staff_ids.append(PLAYER)
    assert 'class="staff' in client.get("/rules").text


def test_nothing_still_loads_the_retired_stylesheets():
    hits = [t.name for t in TEMPLATES.glob("*.html")
            if "dossier.css" in t.read_text(encoding="utf-8")
            or "lan-extra.css" in t.read_text(encoding="utf-8")]
    assert hits == []
    assert not (STATIC / "dossier.css").exists() and not (STATIC / "lan-extra.css").exists()
    assert (STATIC / "site.css").exists()                    # control: the probe can see files


@pytest.mark.parametrize("path", ["/me", "/teams", "/checkin", "/seeds", "/mapskip", "/stations",
                                  "/placements", "/schedule", "/bracket", "/rules"])
def test_player_pages_render_on_the_property_base(client, perm, monkeypatch, path):
    from app import registration
    # The permissive fake answers every query with nothing, which a COUNT(*) never does.
    monkeypatch.setattr(registration, "team_count", lambda: 0)
    monkeypatch.setattr(registration, "pending_count", lambda: 0)
    sign_in(client, PLAYER)
    r = client.get(path)
    assert r.status_code == 200, (path, r.status_code)
    assert "<h1" in r.text                                  # control: the page body rendered
    assert 'data-base="property"' in r.text and "dossier.css" not in r.text
