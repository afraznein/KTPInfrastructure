"""/teams shows who is coming: one card per approved team with its roster on it, and
the same places and player counts /registration gives. Discord ids and SteamIDs
here are made up."""
import re

from test_team_registration import (CAPTAIN, OTHER, cfg, register, sdb,  # noqa: F401
                                    sign_in)

NEW_TEAM = "INSERT INTO lan_teams (edition, name, tag) VALUES (?, ?, ?)"


def _field(client, sdb, cfg, monkeypatch, cap=12):
    """Two staff-added teams and one registration still waiting for approval."""
    cfg(team_cap=cap)
    from app import config, registration
    monkeypatch.setattr(config, "settings", registration.settings)
    from test_team_registration import NEW
    a = sdb.execute(NEW_TEAM, (NEW, "Best Buds", "bb"))
    b = sdb.execute(NEW_TEAM, (NEW, "dicE", ""))
    for tid, n in ((a, "Hopper"), (b, "stealthlol.")):
        sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain) "
                    "VALUES (?, ?, ?, ?, 1)", (NEW, tid, 900 + tid, n))
    sign_in(client, CAPTAIN, "cap")
    assert register(client, name="Waiting").status_code == 303
    client.cookies.clear()
    return a, b


def _main(page):
    return page.split("<main", 1)[1].split("</main>", 1)[0]


def _text(page):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _main(page)))


def test_teams_and_registration_give_the_same_counts(client, sdb, cfg, monkeypatch):
    _field(client, sdb, cfg, monkeypatch)
    teams = _text(client.get("/teams").text)
    reg = _text(client.get("/registration").text)
    # A waiting team is not a confirmed place, but it still holds one under the cap.
    assert "2 of 12 places confirmed, 1 waiting for approval, 9 left." in teams
    assert "3 confirmed players." in teams and "3 confirmed players so far." in reg


def test_the_cards_drop_the_old_vocabulary_and_inline_styles(client, sdb, cfg, monkeypatch):
    _field(client, sdb, cfg, monkeypatch)
    page = client.get("/teams").text
    assert "unit-" not in page
    assert page.count("Not seeded yet") <= 1
    assert "style=" not in page
    assert "short (" not in page


def test_every_listed_team_links_its_page_and_keeps_its_roster(client, sdb, cfg, monkeypatch):
    a, b = _field(client, sdb, cfg, monkeypatch)
    body = _main(client.get("/teams").text).split('id="waiting-h"', 1)[0]
    assert re.search(rf'href="[^"]*/team/{a}">Best Buds</a>', body)
    assert re.search(rf'href="[^"]*/team/{b}">dicE</a>', body)
    assert "Waiting" not in body
    assert "Hopper <span class=\"team-role\">captain</span>" in body


def test_without_a_cap_the_page_counts_teams(client, sdb, cfg, monkeypatch):
    _field(client, sdb, cfg, monkeypatch, cap=None)
    assert "2 teams confirmed, 1 waiting for approval." in _text(client.get("/teams").text)


def test_the_team_page_carries_no_inline_styles(client, sdb, cfg, monkeypatch):
    a, _ = _field(client, sdb, cfg, monkeypatch)
    page = client.get(f"/team/{a}").text
    assert "<style" not in page and "style=" not in page
    assert "Best Buds" in page and "All teams" in page
