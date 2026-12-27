"""Free agents and the SteamID check for staff: one stacked row per listing with its
place control inside it, a result line after placing, the typed SteamIDs first.
The check is the "Unknown to the league" tab of Player identity (ruled 2026-12-14,
reversing the 12-09 ruling that gave it its own sidebar line)."""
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
    assert re.search(r'<option value="\d+" data-name="Alpha" disabled>Alpha, full</option>', html)
    cfg(roster_max=10)
    html = client.get("/admin/free-agents").text                  # control: room is a count
    assert re.search(r'<option value="\d+" data-name="Alpha">Alpha \(1 of 10\)</option>', html)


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
    for name in ("admin_free_agents.html", "admin_identity.html"):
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


def test_the_check_is_a_tab_of_player_identity_and_says_all_known(client, sdb, cfg, monkeypatch):
    _check(monkeypatch)
    sign_in(client, ADMIN, "staff")
    html = client.get("/admin/identity?view=check").text
    assert re.search(r'<h1 class="chapter-title">Player identity</h1>', html)
    assert re.search(r'class="on" aria-current="page">Unknown to the league</a>', html)
    assert "Every rostered SteamID is known to the league" in html


def test_typed_ids_come_first_and_the_name_is_the_link(client, sdb, cfg, monkeypatch):
    _check(monkeypatch, unknown=[_p(1, "proven_pat", True), _p(2, "typed_ted", False)])
    sign_in(client, ADMIN, "staff")
    html = client.get("/admin/identity?view=check").text
    assert "2 of 3 rostered players are not known to the league. Check the typed ones first." in html
    assert html.index("typed_ted") < html.index("proven_pat")
    assert re.search(r'<a href="[^"]*/admin/identity/player/2">typed_ted</a>', html)
    assert ">identity</a>" not in html


def test_every_staff_page_reaches_the_check_through_player_identity(client, sdb, cfg):
    sign_in(client, ADMIN, "staff")
    for path in ("/admin/free-agents", "/admin/registration", "/admin/rosters"):
        html = client.get(path).text
        side = html[html.index('<nav class="staffnav"'):html.index("</nav>", html.index('<nav class="staffnav"'))]
        assert ">Player identity</a>" in side, path
        assert "SteamID check" not in side and "steam-check" not in side, path


def test_the_sidebar_has_no_check_line_and_people_keeps_identity():
    base = src("admin_base.html")
    people = base[base.index('<span class="tag">People</span>'):base.index('<span class="tag">Records and checks</span>')]
    assert "staff('admin_identity', 'Player identity')" in people
    assert "admin_steam_check" not in base


def test_registration_links_the_check_tab(client, sdb, cfg):
    sign_in(client, ADMIN, "staff")
    html = client.get("/admin/registration").text
    assert '<a href="http://testserver/admin/identity?view=check">SteamID check</a>' in html


def test_the_league_lookup_runs_only_on_the_check_tab(client, sdb, cfg, monkeypatch):
    calls = []
    _check(monkeypatch)
    monkeypatch.setattr(steam_routes, "unknown_to_league", lambda: calls.append(1) or {
        "total": 0, "unknown": [], "unchecked": [], "unreadable": []})
    sign_in(client, ADMIN, "staff")
    html = client.get("/admin/identity").text
    assert calls == [] and 'aria-current="page">Search</a>' in html
    assert 'id="identity-q"' in html
    html = client.get("/admin/identity?view=check").text
    assert calls == [1] and 'id="identity-q"' not in html      # control: the tab did ask


def test_the_old_check_url_redirects_to_the_tab(client, sdb, cfg, monkeypatch):
    _check(monkeypatch)
    sign_in(client, ADMIN, "staff")
    r = client.get("/admin/registration/steam-check", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "http://testserver/admin/identity?view=check"
