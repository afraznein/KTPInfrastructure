"""/venue: where the event is and how to get there, on its own page in the Event menu.
Facts only: the page asks a visitor for nothing."""
import datetime
import importlib.util
from pathlib import Path

from app import terms as terms_mod

SITE = Path(__file__).resolve().parents[2] / "wsdod-lan-2026"


def _main(html):
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def test_the_venue_page_names_the_place_and_links_a_map(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    r = client.get("/venue")
    assert r.status_code == 200
    body = _main(r.text)
    assert "<h1>Venue and travel</h1>" in body
    assert "TAP Esports Center (Chinatown)" in body and "924 Cherry St, Philadelphia, PA 19107" in body
    assert 'href="https://www.google.com/maps/search/?api=1&amp;query=924+Cherry+St%2C+Philadelphia%2C+PA+19107"' in body
    assert body.count('class="btn"') == 1


def test_the_venue_page_draws_no_map_and_collects_nothing(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    html = client.get("/venue").text
    assert "<svg" not in html
    body = _main(html)
    assert "<form" not in body and "<input" not in body


def test_unset_dates_say_so_and_set_dates_are_shown(client, fake_db, monkeypatch):
    fake_db.add("FROM lan_settings", None)
    assert "Not set yet." in client.get("/venue").text
    ed = terms_mod.Edition(key="philly-2027", starts_on=datetime.date(2027, 7, 30),
                           ends_on=datetime.date(2027, 8, 1))
    monkeypatch.setattr(terms_mod, "edition_record", lambda *a, **k: ed)
    body = _main(client.get("/venue").text)
    assert "Friday 30 July to Sunday 1 August 2027." in body and "Not set yet" not in body


def test_staff_set_venue_overrides_the_default(client, fake_db, monkeypatch):
    fake_db.add("FROM lan_settings", None)
    ed = terms_mod.Edition(key="philly-2027", venue_name="TAP Esports Center (Chinatown)",
                           venue_address="924 Cherry St Basement, Philadelphia, PA 19107")
    monkeypatch.setattr(terms_mod, "edition_record", lambda *a, **k: ed)
    assert "924 Cherry St Basement, Philadelphia" in client.get("/venue").text


def test_every_page_links_the_venue_from_the_event_menu(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    for path in ("/rules", "/feedback", "/venue"):
        assert '<a href="http://testserver/venue"' in client.get(path).text, path


def test_the_static_home_header_links_the_venue():
    spec = importlib.util.spec_from_file_location("build_site_venue", SITE / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    editions = {"order": ["philly-2027"], "editions": {"philly-2027": {"label": "Philly 2027"}}}
    assert '<a href="/venue">Venue and travel</a>' in mod.render_header("philly-2027", editions, {"philly-2027": ""})


def test_the_travel_copy_left_the_old_briefing_template():
    html = (Path(__file__).resolve().parents[1] / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "<svg" not in html and "dossier" not in html and "Cherry" not in html
