"""The path a registrant walks: the edition reads as a name, /me leads on to
registration, the event nav and titles carry the running edition, and the
2026 draft copy is gone. Discord ids and SteamIDs here are made up."""
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app import auth, config, registration
from app.routes import auth_routes, free_agent_routes, public, registration_routes
from app.templating import templates
from test_team_registration import (CAPTAIN, NEW, OTHER, sdb, sign_in,  # noqa: F401
                                    register)

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"
DISCORD = "https://discord.gg/bDw2NmEFj2"


@pytest.fixture
def upcoming(monkeypatch):
    """LAN_EDITION=philly-2027 in every module that reads settings, config included."""
    def apply(**kw):
        base = dict(edition=NEW, edition_name="", registration_enabled=True,
                    registration_closes="", roster_max=10, team_cap=None, entry_fee="")
        s = replace(config.settings, **{**base, **kw})
        for mod in (config, auth, registration, registration_routes, public,
                    free_agent_routes, auth_routes):
            if hasattr(mod, "settings"):
                monkeypatch.setattr(mod, "settings", s)
        return s
    apply()
    return apply


# ── the name ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("key,name", [("philly-2027", "Philly 2027"),
                                      ("philly-2026", "Philly 2026"),
                                      ("new-york-2028", "New York 2028")])
def test_the_edition_name_is_derived_from_the_key(key, name):
    assert config.edition_label(key) == name


def test_an_explicit_edition_name_wins(upcoming):
    upcoming(edition_name="WSDoD Philly")
    assert config.edition_name() == "WSDoD Philly"


def test_the_registration_pages_show_the_name_not_the_key(client, sdb, upcoming):
    page = client.get("/registration").text
    assert "Register a team · Philly 2027" in page
    assert "philly-2027" not in page


def test_already_on_a_roster_names_the_edition(client, sdb, upcoming):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    r = register(client, name="Second")
    assert r.status_code == 400
    assert "You are already on a Philly 2027 roster." in r.text
    assert "philly-2027" not in r.text


# ── how it works ──────────────────────────────────────────────────────────
def test_registration_says_how_it_works(client, sdb, upcoming):
    page = client.get("/registration").text
    assert "How it works" in page and "Staff approve the team." in page
    assert f'href="{DISCORD}"' in page
    # Each step is a grid row; anything not inside its one span becomes a cell of its own.
    steps = re.search(r'<ol class="reg-steps">(.*?)</ol>', page, re.S).group(1)
    items = re.findall(r"<li>(.*?)</li>", steps, re.S)
    assert len(items) == 3 and all(re.fullmatch(r"<span>.*</span>", i, re.S) for i in items)
    assert '>Teams</a>, and photo' in items[2]


def test_the_captain_page_says_how_it_works(client, sdb, upcoming):
    sign_in(client, CAPTAIN, "cap")
    page = client.get("/register").text
    assert "How it works" in page and f'href="{DISCORD}"' in page


def _main(page):
    return page.split("<main", 1)[1].split("</main>", 1)[0]


def test_the_action_comes_before_the_steps(client, sdb, upcoming):
    body = _main(client.get("/registration").text)
    assert body.index(">Register a team</a>") < body.index("<ol")
    assert body.count('class="btn"') == 1


def test_registration_says_tba_nowhere_and_links_the_discord_once(client, sdb, upcoming):
    page = client.get("/registration").text
    assert "TBA" not in page
    assert page.count("discord.gg") == 2          # the page once, the footer once
    assert "Not set yet: the entry fee, the closing date and the team cap." in page


def test_set_terms_read_as_sentences(client, sdb, upcoming):
    upcoming(entry_fee="$160", team_cap=12, registration_closes="2027-03-01T23:59:00-05:00")
    page = client.get("/registration").text
    assert "The entry fee is $160." in page and "Registration closes 01 Mar 2027." in page
    assert "Not set yet" not in page
    assert "0 of 12 places taken." in page


def test_the_seats_are_stated_once(client, sdb, upcoming):
    page = client.get("/registration").text
    assert len(re.findall(r"\b\d+ seats\b", page)) == 1 and "The venue has " in page


def test_a_rostered_player_manages_rather_than_registers(client, sdb, upcoming):
    sign_in(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    body = _main(client.get("/registration").text)
    assert "You are on <b>" in body and ">Manage registration</a>" in body
    assert ">Register a team</a>" not in body


def test_registration_closed_gives_the_reason_and_no_button(client, sdb, upcoming):
    upcoming(registration_enabled=False)
    body = _main(client.get("/registration").text)
    assert "Registration is not open yet." in body and 'class="btn"' not in body


def test_register_signed_out_still_goes_to_discord_sign_in(client, sdb, upcoming):
    r = client.get("/register", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/login?next=/register")


# ── titles ────────────────────────────────────────────────────────────────
_TITLE = re.compile(r"{%\s*block title\s*%}(.*?){%\s*endblock\s*%}", re.S)


def _titles():
    for p in sorted(TEMPLATES.glob("*.html")):
        for m in _TITLE.finditer(p.read_text(encoding="utf-8")):
            yield p.name, m.group(1)


def test_every_title_is_found():
    # Control: a regex that matched nothing would pass the check below vacuously.
    assert len(list(_titles())) >= 30


def test_no_rendered_title_says_lan_2026_under_the_2027_edition(upcoming):
    edition_titles = 0
    for name, src in _titles():
        out = templates.env.from_string(src).render(
            team={"name": "Alpha"}, teams=[{"display_name": "A"}, {"display_name": "B"}],
            map="dod_anzio", edition_label="Philly 2027", held_title="Demos")
        assert "LAN 2026" not in out, (name, out)
        edition_titles += "Philly 2027" in out
    assert edition_titles >= 23, edition_titles


def test_the_page_title_carries_the_edition(client, sdb, upcoming):
    assert "<title>Teams · Philly 2027 · WSDoD</title>" in client.get("/teams").text


# ── /me ───────────────────────────────────────────────────────────────────
def test_me_sends_a_rosterless_user_to_registration(client, sdb, upcoming):
    sign_in(client, OTHER, "someone")
    page = client.get("/me").text
    assert 'href="http://testserver/register"' in page
    assert 'href="http://testserver/free-agents"' in page
    assert "Philly 2027 roster" in page
    assert "drafted" not in page


def test_me_does_not_offer_registration_once_closed(client, sdb, upcoming):
    upcoming(registration_enabled=False)
    sign_in(client, OTHER, "someone")
    page = client.get("/me").text
    assert "Registration is not open yet." in page
    assert 'href="http://testserver/register"' not in page
    assert f'href="{DISCORD}"' in page


def test_me_still_shows_a_rostered_player_their_team(client, sdb, upcoming):
    sign_in(client, CAPTAIN, "cap")
    assert register(client, name="Alpha").status_code == 303
    page = client.get("/me").text
    assert "Alpha" in page and "UNLINKED" not in page


# ── the event nav ─────────────────────────────────────────────────────────
def test_the_event_nav_brand_goes_home(client, sdb, upcoming):
    page = client.get("/teams").text
    assert '<a class="site-brand" href="http://testserver/">' in page


# ── the 2026 draft copy ───────────────────────────────────────────────────
def test_teams_speaks_of_registered_teams(client, sdb, upcoming):
    page = client.get("/teams").text
    assert "drafted" not in page.lower() and "Friday draft" not in page
    assert "once staff approve its registration" in page


@pytest.mark.parametrize("name", ["me.html", "teams.html"])
def test_the_draft_strings_are_gone_from_the_registration_path(name):
    src = (TEMPLATES / name).read_text(encoding="utf-8")
    assert "drafted" not in src.lower() and "Friday draft" not in src
