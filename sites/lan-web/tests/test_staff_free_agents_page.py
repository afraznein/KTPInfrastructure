"""Free agents and SteamID check for staff: one stacked row per listing with its
place control inside it, a result line after placing, the typed SteamIDs first,
and SteamID check reachable from every staff page."""
import re
from dataclasses import replace

import pytest

from app import free_agents as fa
from app.routes import free_agent_routes, steam_routes
from test_free_agents import cfg, list_me, listed, sdb, team_id  # noqa: F401
from test_page_names_and_wording import src
from test_team_registration import ADMIN, post, sign_in


def staff_main(html):
    return html[html.index('<div class="staff-main">'):]


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(free_agent_routes.notify, "notify_user", lambda did, text: True)
    monkeypatch.setattr(free_agent_routes.notify, "notify_captains", lambda ids, text: 1)


# ── free agents ──────────────────────────────────────────────────────────
def test_each_listing_is_a_row_with_its_own_place_form(client, listed, team_id):
    sign_in(client, ADMIN, "staff")
    html = staff_main(client.get("/admin/free-agents").text)
    assert "<table" not in html
    row = re.search(rf'<li class="fa-row" id="agent-{listed["id"]}">(.*?)</li>', html, re.S)
    assert row and "lonewolf" in row.group(1)
    assert "/admin/free-agents/place" in row.group(1) and "/admin/free-agents/remove" in row.group(1)
    assert "Choose a team" in row.group(1) and "as a sub" in row.group(1)


def test_the_form_actions_are_place_and_remove_only(client, listed, team_id):
    sign_in(client, ADMIN, "staff")
    html = staff_main(client.get("/admin/free-agents").text)
    acts = set(re.findall(r'<form[^>]*method="post"[^>]*action="[^"]*(/admin/free-agents/\w+)"', html))
    assert acts == {"/admin/free-agents/place", "/admin/free-agents/remove"}
    assert html.count("<form") == 2


def test_a_full_team_says_so_in_the_list(client, sdb, cfg, listed, team_id):
    cfg(roster_max=1)
    sign_in(client, ADMIN, "staff")
    html = client.get("/admin/free-agents").text
    assert re.search(r'<option value="\d+" disabled>Alpha, full</option>', html)
    cfg(roster_max=10)
    html = client.get("/admin/free-agents").text                  # control: room is a count
    assert re.search(r'<option value="\d+">Alpha \(1 of 10\)</option>', html)


def test_no_agents_is_one_sentence_and_no_form(client, sdb, cfg):
    sign_in(client, ADMIN, "staff")
    html = staff_main(client.get("/admin/free-agents").text)
    assert "No free agents are listed" in html and "<form" not in html


def test_placing_shows_a_result_line_once(client, sdb, listed, team_id, quiet):
    sign_in(client, ADMIN, "staff")
    r = post(client, "/admin/free-agents/place", agent_id=str(listed["id"]), team_id=str(team_id))
    assert r.status_code == 303
    html = client.get("/admin/free-agents").text
    assert re.search(r'role="status">Placed lonewolf on Alpha\. The player and the captain were told', html)
    assert "Placed lonewolf" not in client.get("/admin/free-agents").text


def test_removing_shows_a_result_line(client, sdb, listed):
    sign_in(client, ADMIN, "staff")
    r = post(client, "/admin/free-agents/remove", agent_id=str(listed["id"]))
    assert r.status_code == 303, r.text
    html = client.get("/admin/free-agents").text
    assert "Removed lonewolf&#39;s listing." in html
    post(client, "/admin/free-agents/remove", agent_id=str(listed["id"]))
    assert "That listing is already gone." in client.get("/admin/free-agents").text


def test_no_inline_styles_and_no_old_names():
    for name in ("admin_free_agents.html", "admin_steam_check.html"):
        html = src(name)
        assert html.count("style=") == 0
        assert "Event control" not in html


# ── SteamID check ────────────────────────────────────────────────────────
def _check(monkeypatch, unknown=(), unchecked=(), total=3, configured=True):
    monkeypatch.setattr(steam_routes, "unknown_to_league", lambda: {
        "total": total, "unknown": list(unknown), "unchecked": list(unchecked), "unreadable": []})
    monkeypatch.setattr(fa, "admin_list", lambda: [])
    monkeypatch.setattr(steam_routes.free_agents, "admin_list", lambda: [])
    if configured:
        monkeypatch.setattr(steam_routes, "settings", replace(
            steam_routes.settings, league_history_url="https://league.example/h",
            league_history_secret="s"))


def _p(pid, name, verified):
    return {"id": pid, "display_name": name, "team_name": "Alpha", "steam_id": "STEAM_0:1:1",
            "steam_id64": "765", "steam_verified_at": "2027-01-01" if verified else None, "lan": []}


def test_the_check_is_named_for_the_sidebar_and_says_all_known(client, sdb, cfg, monkeypatch):
    _check(monkeypatch)
    sign_in(client, ADMIN, "staff")
    html = client.get("/admin/registration/steam-check").text
    assert re.search(r'<h1 class="chapter-title">SteamID check</h1>', html)
    assert "Every rostered SteamID is known to the league" in html


def test_typed_ids_come_first_and_the_name_is_the_link(client, sdb, cfg, monkeypatch):
    _check(monkeypatch, unknown=[_p(1, "proven_pat", True), _p(2, "typed_ted", False)])
    sign_in(client, ADMIN, "staff")
    html = client.get("/admin/registration/steam-check").text
    assert "2 of 3 rostered players are not known to the league. Check the typed ones first." in html
    assert html.index("typed_ted") < html.index("proven_pat")
    assert re.search(r'<a href="[^"]*/admin/identity/player/2">typed_ted</a>', html)
    assert ">identity</a>" not in html


def test_every_staff_page_links_the_steamid_check(client, sdb, cfg):
    sign_in(client, ADMIN, "staff")
    for path in ("/admin/free-agents", "/admin/registration", "/admin/rosters"):
        html = client.get(path).text
        side = html[html.index('<nav class="staffnav"'):html.index("</nav>", html.index('<nav class="staffnav"'))]
        assert ">SteamID check</a>" in side, path


def test_the_sidebar_lists_the_check_under_people():
    base = src("admin_base.html")
    people = base[base.index('<span class="tag">People</span>'):base.index('<span class="tag">Records</span>')]
    assert "staff('admin_steam_check', 'SteamID check')" in people
