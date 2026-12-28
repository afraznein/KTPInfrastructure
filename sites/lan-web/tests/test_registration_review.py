"""Registration review: the waiting teams first, one brass button, a result line
after every staff action that lands back on the team, and the paid marks only
once there is a fee to be paid. Through the real routes against SQLite."""
import re
from pathlib import Path

import pytest

from app import paid
from app.routes import registration_routes
from test_team_registration import (ADMIN, CAPTAIN, OTHER, STEAM_C, cfg, post, register,  # noqa: F401
                                    sdb, sign_in)

TEMPLATE = Path(__file__).resolve().parent.parent / "app" / "templates" / "admin_registration.html"
ACTIONS = {"admin_registration_approve", "admin_registration_rename", "admin_player_paid",
           "admin_invite_resend", "admin_invite_remove", "admin_registration_refuse"}


@pytest.fixture
def dms(monkeypatch):
    sent = []
    monkeypatch.setattr(registration_routes.notify, "notify_captains",
                        lambda ids, text: sent.append((list(ids), text)) or 1)
    return sent


@pytest.fixture
def two(client, sdb, cfg, dms, monkeypatch):
    """Echo waits for approval; Bravo is approved."""
    monkeypatch.setattr(paid, "settings", registration_routes.settings)
    sign_in(client, OTHER, "cap2")
    assert register(client, name="Bravo", steam=STEAM_C).status_code == 303
    sign_in(client, CAPTAIN, "cap")
    assert register(client, name="Echo").status_code == 303
    ids = {n: sdb.one("SELECT id FROM lan_teams WHERE name=?", n)["id"] for n in ("Bravo", "Echo")}
    sign_in(client, ADMIN, "staff")
    assert post(client, "/admin/registration/approve", team_id=str(ids["Bravo"]), approve="1").status_code == 303
    client.get("/admin/registration")                       # spends the approval's result line
    return ids


def page(client, **params):
    r = client.get("/admin/registration", params=params)
    assert r.status_code == 200
    return r.text


def actions(html):
    return set(re.findall(r'<form[^>]*method="post"[^>]*action="[^"]*?/admin/registration/([\w/]+)"', html))


def test_the_waiting_team_comes_before_the_search_and_the_approved_teams(client, two):
    html = page(client)
    approve = re.search(r'<form[^>]*action="[^"]*/admin/registration/approve"[^>]*class="reg-approve"', html)
    assert approve
    assert approve.start() < html.index('role="search"') < html.index(">Bravo<")
    assert html.index(">Echo") < html.index('role="search"')


def test_exactly_one_brass_button(client, two):
    assert page(client).count('class="btn"') == 1


def test_no_brass_when_nothing_is_waiting(client, sdb, two):
    post(client, "/admin/registration/approve", team_id=str(two["Echo"]), approve="1")
    html = page(client)
    assert html.count('class="btn"') == 0                    # control below: Approve made it go
    assert "No team is waiting. 2 approved teams are below." in html


def test_the_second_waiting_team_is_not_brass(client, sdb, two):
    post(client, "/admin/registration/approve", team_id=str(two["Bravo"]), reason="check roster")
    html = page(client)
    assert html.count('class="btn"') == 1 and html.count('class="btn btn--outline">Approve') == 1


def test_no_inline_styles_and_no_old_words(client, two):
    html = page(client)
    main = html[html.index('<div class="staff-main">'):]
    assert main.count("style=") == 0
    assert TEMPLATE.read_text(encoding="utf-8").count("style=") == 0
    for gone in ("Event control", "PENDING", "Unapprove", "APPROVED"):
        assert gone not in html
    assert "<h1 class=\"chapter-title\">Registration</h1>" in html


def test_every_team_block_has_an_anchor(client, two):
    html = page(client)
    for tid in two.values():
        assert f'id="team-{tid}"' in html


def test_approved_teams_are_closed_rows(client, two):
    html = page(client)
    row = re.search(rf'<details class="reg-team" id="team-{two["Bravo"]}"([^>]*)>', html)
    assert row and "open" not in row.group(1)
    assert re.search(rf'<details class="reg-team" id="team-{two["Bravo"]}" open>',
                     page(client, open=str(two["Bravo"])))


def test_the_form_actions_are_the_known_ones(client, sdb, two, cfg):
    cfg(entry_fee="$40")
    sign_in(client, CAPTAIN, "cap")
    post(client, "/register/invite", label="rifle")
    sdb.execute("UPDATE lan_teams SET pending_name='Echo Two' WHERE name='Bravo'")
    sign_in(client, ADMIN, "staff")
    found = actions(page(client))
    names = {"approve": "admin_registration_approve", "rename": "admin_registration_rename",
             "paid": "admin_player_paid", "invite/resend": "admin_invite_resend",
             "invite/remove": "admin_invite_remove", "refuse": "admin_registration_refuse"}
    assert {names[a] for a in found} == ACTIONS


def test_approve_lands_back_on_the_team_with_the_search_kept(client, two, dms):
    r = post(client, "/admin/registration/approve", team_id=str(two["Echo"]), approve="1",
             show="pending", q="echo")
    assert r.status_code == 303
    assert r.headers["location"].endswith(f"?show=pending&q=echo#team-{two['Echo']}")
    html = page(client)
    assert re.search(r'role="status">Approved Echo\. The captain was told on Discord\.', html)
    assert f'?open={two["Echo"]}#team-{two["Echo"]}">Send back</a>' in html
    assert "Approved Echo." not in page(client)                 # shown once


def test_approve_asks_nothing(client, two):
    form = re.search(r'<form[^>]*class="reg-approve"[^>]*>', page(client)).group(0)
    assert "data-confirm" not in form


def test_the_result_says_when_the_captain_was_not_told(client, two, monkeypatch):
    monkeypatch.setattr(registration_routes.notify, "notify_captains", lambda ids, text: 0)
    post(client, "/admin/registration/approve", team_id=str(two["Echo"]), approve="1")
    assert "The captain could not be told on Discord" in page(client)


def test_a_stale_action_says_not_done(client, two):
    post(client, "/admin/registration/approve", team_id=str(two["Bravo"]), approve="1")
    assert "Not done: Bravo is already approved." in page(client)
    post(client, "/admin/registration/invite/remove", invite_id="9999")
    assert "Not done: that invite is no longer waiting." in page(client)


def test_a_filter_and_search_ride_on_every_staff_form(client, sdb, two, cfg):
    cfg(entry_fee="$40")
    html = page(client, show="approved", q="bra")
    html = html[html.index('<div class="staff-main">'):]
    forms = re.findall(r'<form[^>]*method="post".*?</form>', html, re.S)
    assert forms and all('name="show" value="approved"' in f and 'name="q" value="bra"' in f for f in forms)


def test_paid_marks_hide_until_a_fee_is_set(client, two, cfg):
    html = page(client)
    for gone in ("fee-badge", "Mark paid", "/admin/registration/paid", 'value="unpaid"', "not paid"):
        assert gone not in html
    cfg(entry_fee="$40")
    html = page(client)                                         # control: the fee brings them back
    assert "Mark paid" in html and 'value="unpaid"' in html and "fee-unpaid" in html


def test_the_unpaid_filter_is_all_teams_without_a_fee(client, two):
    html = page(client, show="unpaid")
    assert html.count('id="team-') == 2


def test_marking_paid_says_so_and_returns_to_the_player(client, sdb, two, cfg):
    cfg(entry_fee="$40")
    pid = sdb.one("SELECT id FROM lan_players WHERE display_name='cap'")["id"]
    r = post(client, "/admin/registration/paid", player_id=str(pid), paid="1", show="pending")
    assert r.headers["location"].endswith(f"?show=pending#player-{pid}")
    assert "Marked cap paid." in page(client)


def test_the_run_sheet_review_link_opens_the_waiting_filter():
    admin = (TEMPLATE.parent / "admin.html").read_text(encoding="utf-8")
    review = re.search(r'<a href="([^"]*)">Review</a>', admin)
    assert review and review.group(1) == "{{ url_for('admin_registration') }}?show=pending"
