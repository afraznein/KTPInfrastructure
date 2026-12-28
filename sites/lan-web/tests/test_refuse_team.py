"""Staff can refuse a waiting team with a reason: the captain is told, the roster
stays, the place is freed, and approving it later still works."""
from app import insights, registration
from test_registration_review import dms, page, two  # noqa: F401  (fixtures)
from test_team_registration import ADMIN, CAPTAIN, OTHER, cfg, post, sdb, sign_in  # noqa: F401

WHY = "No contact details for half the roster"


def refuse(client, tid, reason=WHY):
    return post(client, "/admin/registration/refuse", team_id=str(tid), reason=reason)


def log(sdb, action="team_refuse"):  # noqa: F811
    return sdb.query_all("SELECT target, new_value FROM lan_admin_audit WHERE action=%s", (action,))


def test_refusing_needs_a_reason(client, sdb, two, dms):  # noqa: F811
    assert refuse(client, two["Echo"], "  ").status_code == 303
    assert "say why Echo is refused" in page(client)
    assert log(sdb) == [] and not any("not accept" in m for _, m in dms)


def test_a_refused_team_is_told_why_and_keeps_its_roster(client, sdb, two, dms):  # noqa: F811
    players = sdb.one("SELECT COUNT(*) AS n FROM lan_players WHERE team_id=?", two["Echo"])["n"]
    assert players and refuse(client, two["Echo"]).status_code == 303
    assert log(sdb) == [{"target": f"team:{two['Echo']}", "new_value": f"refused: {WHY}"}]
    ids, message = dms[-1]
    assert ids == [two["Echo"]] and WHY in message
    assert sdb.one("SELECT COUNT(*) AS n FROM lan_players WHERE team_id=?", two["Echo"])["n"] == players


def test_a_refused_team_no_longer_waits_or_holds_a_place(client, sdb, two):  # noqa: F811
    assert registration.team_count() == 2 and registration.pending_count() == 1
    refuse(client, two["Echo"])
    assert registration.team_count() == 1 and registration.pending_count() == 0
    html = page(client)
    assert "No team is waiting." in html and "1 refused" in html
    assert WHY in html[html.index('id="refused"'):]
    assert "Approve Echo after all" in html
    assert "Approve Echo after all" not in page(client, show="pending")


def test_the_captain_reads_the_reason_on_the_registration_page(client, sdb, two):  # noqa: F811
    refuse(client, two["Echo"])
    client.cookies.clear()
    sign_in(client, CAPTAIN, "cap")
    html = client.get("/register").text
    assert "not accepted" in html and WHY in html and "awaiting approval" not in html


def test_a_refused_team_can_still_be_approved(client, sdb, two):  # noqa: F811
    refuse(client, two["Echo"])
    post(client, "/admin/registration/approve", team_id=str(two["Echo"]), approve="1")
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", two["Echo"])["approved_at"]
    assert 'id="refused"' not in page(client) and registration.team_count() == 2
    # Sent back later, it waits again: the older refusal no longer counts.
    post(client, "/admin/registration/approve", team_id=str(two["Echo"]), reason="check the roster")
    assert registration.refusals([two["Echo"]]) == {}


def test_an_approved_team_is_not_refused(client, sdb, two):  # noqa: F811
    refuse(client, two["Bravo"])
    assert "Bravo is already approved" in page(client)
    assert log(sdb) == [] and registration.refusals([two["Bravo"]]) == {}
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", two["Bravo"])["approved_at"]


def test_only_staff_refuse(client, sdb, two):  # noqa: F811
    client.cookies.clear()
    sign_in(client, OTHER, "cap2")
    assert refuse(client, two["Echo"]).status_code == 403
    assert log(sdb) == []


def test_insights_stop_counting_a_refused_team_as_waiting(client, sdb, two, monkeypatch):  # noqa: F811
    refuse(client, two["Echo"])
    rows = [{"id": two["Echo"], "name": "Echo", "registered_by": CAPTAIN, "approved_at": None,
             "checked_in_at": None, "age_h": 9, "players": 1, "open_invites": 0}]
    assert insights.stalled(rows, [])["waiting"] == []
