"""Map veto leads with whose turn it is and makes each map tile its own ban
button; placements put the staff form first and ask before publishing."""
import json
import re
from pathlib import Path

from app import seeding
from conftest import sign_in

from test_approved_teams_only import field  # noqa: F401  (fixture)
from test_edition_isolation import NEW, edition, sdb  # noqa: F401  (fixtures)
from test_event_pages_held import map_ballots  # noqa: F401  (fixture)
from test_event_staff_shell import _main, drawn, staff  # noqa: F401  (fixtures)
from test_team_veto_render import CAPTAIN, MKEY, seeded  # noqa: F401  (fixture)
from test_veto_confirm_undo import STAFF, page  # noqa: F401  (fixture)

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "site.css"
HEX = ("#b8902f", "#9aa0a6", "#a9743c")


def _veto(client):
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200, r.text[:300]
    return r.text.split("<main", 1)[1]


def test_on_a_ban_turn_the_turn_leads_and_each_map_is_its_own_button(client, page):
    sign_in(client, CAPTAIN, "cap")
    html = _veto(client)
    form = re.search(r'<form[^>]*/veto/QF1/act"[^>]*class="vt-pool".*?</form>', html, re.S).group(0)
    buttons = re.findall(r'<button type="submit" name="map" value="([^"]+)"', form)
    assert buttons and "anzio" not in buttons       # already banned: a tile, not a button
    assert html.index("Your turn: ban a map") < html.index(f">{buttons[0]}<")
    text = re.sub(r"<[^>]+>", " ", html)
    for mp in buttons:
        assert len(re.findall(rf"\b{re.escape(mp)}\b", text)) == 1, mp  # once in the pool, no second row
    assert "Ban " + buttons[0] not in text
    assert "<style" not in html


def test_a_ban_is_struck_in_khaki_not_in_the_error_colour(client, page):
    sign_in(client, CAPTAIN, "cap")
    tile = re.search(r'<div class="vt-map ban">.*?</div>', _veto(client), re.S).group(0)
    assert "anzio" in tile and "destructive" not in tile
    rules = re.findall(r"\.vt-map\.ban[^{]*\{([^}]*)\}", CSS.read_text(encoding="utf-8"))
    assert rules and not any("destructive" in r or "alert" in r for r in rules)


def test_staff_controls_are_quiet_and_reset_is_destructive(client, page):
    sign_in(client, STAFF, "staff")
    html = _veto(client)
    assert "(staff)" not in html
    reset = re.search(r'<form[^>]*/admin/veto/QF1/reset".*?</form>', html, re.S).group(0)
    assert "btn--destructive" in reset and "Every ban and pick is cleared" in reset
    undo = re.search(r'<form[^>]*/admin/veto/QF1/undo".*?</form>', html, re.S).group(0)
    assert "btn--outline" in undo and "btn--destructive" not in undo


def test_placements_staff_form_comes_first_and_publish_asks(client, drawn, field, staff):
    order = sorted(field["public"])
    seeding.set_setting("final_placements", json.dumps(order))
    html = _main(client.get("/placements").text)
    assert html.index("/admin/placements/set") < html.index('class="place-table"')
    publish = re.search(r'<button type="submit"[^>]*>\s*Publish (?:changes|placements)</button>', html).group(0)
    assert "data-confirm=" in publish
    clear = re.search(r'<button[^>]*name="clear"[^>]*>', html).group(0)
    assert "btn--destructive" in clear and "data-confirm=" in clear
    assert "<style" not in html
    assert not any(h in html for h in HEX)


def test_the_public_champion_is_a_brass_name_with_a_plain_label(client, drawn, field, monkeypatch):
    from app import placements
    monkeypatch.setattr(placements, "bracket_champion", lambda: "Staff 1")
    html = client.get("/placements").text
    assert '<span class="pl-champ-label">Champion</span> <span class="pl-champ-name">Staff 1</span>' in html
    assert "CHAMPION" not in html and "<style" not in html
    assert not any(h in CSS.read_text(encoding="utf-8") for h in HEX)


def test_staff_get_the_veto_inside_the_staff_shell(client, page):
    sign_in(client, STAFF, "staff")
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200
    assert 'class="staff-shell"' in r.text and '<nav class="staffnav"' in r.text
    main = r.text[r.text.index('<div class="staff-main">'):]
    assert "/admin/veto/QF1/reset" in main  # the staff tools sit in the shell's body
    assert len(re.findall(r"<h1[^>]*>", r.text)) == 1


def test_a_captain_gets_the_veto_without_the_shell(client, page):
    sign_in(client, CAPTAIN, "cap")
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200 and "Your turn: ban a map" in r.text  # control: the page rendered
    assert "staff-shell" not in r.text and "staffnav" not in r.text
    assert len(re.findall(r"<h1[^>]*>", r.text)) == 1
