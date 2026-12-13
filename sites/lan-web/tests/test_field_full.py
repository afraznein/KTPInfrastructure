"""The place count and a full field: a team staff sent back holds no place, every
page counts places the same way, a full field says so before sign-in, and staff
cannot approve a sent-back team past the cap. Through the real routes against
SQLite. Discord ids here are made up."""
import re

import pytest

from app import registration
from app.routes import registration_routes
from test_team_registration import ADMIN, NEW, cfg, post, sdb, sign_in  # noqa: F401

TEAM = ("INSERT INTO lan_teams (edition, name, tag, registered_by, registered_at, approved_at) "
        "VALUES (?, ?, ?, ?, ?, ?)")
UNAPPROVE = ("INSERT INTO lan_admin_audit (actor, action, target, old_value, new_value) "
             "VALUES (1, 'team_unapprove', ?, 'approved', 'pending: short a rifle')")


# The page's own button; the site header's nav link of the same name stays.
BUTTON = re.compile(r'<a class="btn" href="[^"]*/regist[^"]*">Register a team</a>')


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _field(page: str) -> str:
    return _text(page.split('id="field"', 1)[1].split("</p>", 1)[0])


@pytest.fixture
def dms(monkeypatch):
    sent = []
    monkeypatch.setattr(registration_routes.notify, "notify_captains",
                        lambda ids, text: sent.append((list(ids), text)) or 1)
    return sent


@pytest.fixture
def cap(cfg, monkeypatch):  # noqa: F811
    def apply(n):
        cfg(team_cap=n)
        from app import config
        monkeypatch.setattr(config, "settings", registration.settings)
    return apply


def _teams(sdb, approved=1, waiting=1, sent_back=1):  # noqa: F811
    ids = {"approved": [], "waiting": [], "back": []}
    for i in range(approved):
        ids["approved"].append(sdb.execute(TEAM, (NEW, f"Okay {i}", None, 5100 + i, "2027-01-01", "2027-01-02")))
    for i in range(waiting):
        ids["waiting"].append(sdb.execute(TEAM, (NEW, f"Wait {i}", None, 5200 + i, "2027-01-01", None)))
    for i in range(sent_back):
        tid = sdb.execute(TEAM, (NEW, f"Back {i}", None, 5300 + i, "2027-01-01", None))
        sdb.execute(UNAPPROVE, (f"team:{tid}",))
        ids["back"].append(tid)
    return ids


# ── a sent-back team holds no place ────────────────────────────────────────
def test_a_sent_back_team_is_left_out_of_every_count(client, sdb, cap):  # noqa: F811
    cap(14)
    _teams(sdb, approved=7, waiting=4, sent_back=1)
    assert registration.team_count() == 11
    assert registration.pending_count() == 4
    assert len(registration.waiting_teams()) == 4
    teams = _field(client.get("/teams").text)
    assert "7 of 14 places confirmed, 4 waiting for approval, 3 left." in teams
    reg = _field(client.get("/registration").text)
    assert "11 of 14 places taken, 4 of them waiting for staff approval." in reg


def test_a_reapproved_team_holds_its_place_again(client, sdb, cap):  # noqa: F811
    cap(14)
    ids = _teams(sdb, approved=1, waiting=0, sent_back=1)
    assert registration.team_count() == 1
    sdb.execute("UPDATE lan_teams SET approved_at='2027-01-05' WHERE id=?", (ids["back"][0],))
    assert registration.team_count() == 2


def test_a_sent_back_team_frees_a_place_for_a_new_registration(client, sdb, cap):  # noqa: F811
    cap(2)
    _teams(sdb, approved=1, waiting=0, sent_back=1)
    assert not registration.team_cap_reached()
    stmt, params = registration.team_insert_within_cap("Newcomer", None, 5999)
    sdb.execute(stmt, params)
    assert sdb.count("lan_teams", name="Newcomer") == 1
    stmt, params = registration.team_insert_within_cap("One Too Many", None, 5998)
    sdb.execute(stmt, params)
    assert sdb.count("lan_teams", name="One Too Many") == 0


# ── a full field says so before sign-in ────────────────────────────────────
@pytest.mark.parametrize("path", ["/registration", "/teams"])
def test_a_full_field_says_so_before_sign_in(client, sdb, cap, path):  # noqa: F811
    cap(2)
    _teams(sdb, approved=1, waiting=1, sent_back=0)
    client.cookies.clear()
    page = client.get(path).text
    assert 'id="field-full"' in page and "The field is full." in page
    note = page.split('id="field-full"', 1)[1].split("</div>", 1)[0]
    assert '/free-agents"' in note and "discord.gg/" in note
    assert not BUTTON.search(page)


@pytest.mark.parametrize("path", ["/registration", "/teams"])
def test_a_field_with_room_keeps_the_register_button(client, sdb, cap, path):  # noqa: F811
    cap(3)
    _teams(sdb, approved=1, waiting=1, sent_back=1)
    page = client.get(path).text
    assert 'id="field-full"' not in page
    assert BUTTON.search(page)


def test_registering_into_a_full_field_is_still_refused(client, sdb, cap):  # noqa: F811
    from test_team_registration import CAPTAIN, register
    cap(2)
    _teams(sdb, approved=1, waiting=1, sent_back=0)
    sign_in(client, CAPTAIN, "cap")
    r = register(client, name="Latecomer")
    assert r.status_code == 400
    assert sdb.count("lan_teams", name="Latecomer") == 0


# ── staff approval at the cap ──────────────────────────────────────────────
def test_approving_a_sent_back_team_into_a_full_field_is_refused(client, sdb, cap, dms):  # noqa: F811
    cap(2)
    ids = _teams(sdb, approved=1, waiting=1, sent_back=1)
    back = ids["back"][0]
    sign_in(client, ADMIN, "staff")
    page = client.get("/admin/registration").text
    assert f'id="full-{back}"' in page
    assert "2 of 2 places taken" in _text(page)
    r = post(client, "/admin/registration/approve", team_id=str(back), approve="1")
    assert r.status_code == 303
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", back)["approved_at"] is None
    assert sdb.count("lan_admin_audit", action="team_approve") == 0 and not dms
    assert "the field is full" in client.get(r.headers["location"]).text


def test_the_sql_guard_refuses_even_when_the_early_check_misses(client, sdb, cap, dms, monkeypatch):  # noqa: F811
    cap(2)
    ids = _teams(sdb, approved=1, waiting=1, sent_back=1)
    monkeypatch.setattr(registration, "field_full", lambda: False)
    sign_in(client, ADMIN, "staff")
    post(client, "/admin/registration/approve", team_id=str(ids["back"][0]), approve="1")
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", ids["back"][0])["approved_at"] is None
    assert sdb.count("lan_admin_audit", action="team_approve") == 0 and not dms


def test_approving_a_sent_back_team_with_room_works(client, sdb, cap, dms):  # noqa: F811
    cap(3)
    ids = _teams(sdb, approved=1, waiting=1, sent_back=1)
    sign_in(client, ADMIN, "staff")
    post(client, "/admin/registration/approve", team_id=str(ids["back"][0]), approve="1")
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", ids["back"][0])["approved_at"]
    assert sdb.count("lan_admin_audit", action="team_approve") == 1 and len(dms) == 1
    assert registration.team_count() == 3


def test_approving_a_waiting_team_at_the_cap_still_works(client, sdb, cap, dms):  # noqa: F811
    cap(2)
    ids = _teams(sdb, approved=1, waiting=1, sent_back=1)
    sign_in(client, ADMIN, "staff")
    post(client, "/admin/registration/approve", team_id=str(ids["waiting"][0]), approve="1")
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", ids["waiting"][0])["approved_at"]


def test_a_send_back_racing_the_approval_cannot_push_the_field_past_the_cap(client, sdb, cap, dms, monkeypatch):  # noqa: F811
    """Another staff member approves the team, sends it back and a new team takes the
    freed place, all after this request read the team as never sent back."""
    from test_team_registration import CAPTAIN
    cap(2)
    ids = _teams(sdb, approved=1, waiting=1, sent_back=0)
    tid = ids["waiting"][0]
    real = registration.is_sent_back

    def stale_read(team_id):
        before = real(team_id)
        sdb.execute(UNAPPROVE, (f"team:{tid}",))
        stmt, params = registration.team_insert_within_cap("Took The Place", None, CAPTAIN)
        sdb.execute(stmt, params)
        return before

    monkeypatch.setattr(registration, "is_sent_back", stale_read)
    sign_in(client, ADMIN, "staff")
    post(client, "/admin/registration/approve", team_id=str(tid), approve="1")
    assert sdb.count("lan_teams", name="Took The Place") == 1
    assert sdb.one("SELECT approved_at FROM lan_teams WHERE id=?", tid)["approved_at"] is None
    assert registration.team_count() == 2
    assert sdb.count("lan_admin_audit", action="team_approve") == 0 and not dms


# ── a send-back says it releases the place ─────────────────────────────────
def _sendback_confirm(page: str, name: str) -> str:
    return re.search(rf'data-confirm="(Send {name} back to awaiting approval[^"]*)"', page).group(1)


def test_the_send_back_confirm_says_the_place_is_released(client, sdb, cap):  # noqa: F811
    cap(3)
    _teams(sdb, approved=1, waiting=0, sent_back=0)
    sign_in(client, ADMIN, "staff")
    text = _sendback_confirm(client.get("/admin/registration").text, "Okay 0")
    assert "gives up its place in the field" in text
    assert "is refused" not in text


def test_the_send_back_confirm_warns_when_the_field_is_full(client, sdb, cap):  # noqa: F811
    cap(2)
    _teams(sdb, approved=1, waiting=1, sent_back=0)
    sign_in(client, ADMIN, "staff")
    text = _sendback_confirm(client.get("/admin/registration").text, "Okay 0")
    assert "gives up its place in the field" in text
    assert "The field is full: another team can take that place, and then approving Okay 0 again is refused" in text


def test_the_send_back_dm_tells_the_captain_the_place_is_released(client, sdb, cap, dms):  # noqa: F811
    cap(3)
    ids = _teams(sdb, approved=1, waiting=0, sent_back=0)
    sign_in(client, ADMIN, "staff")
    post(client, "/admin/registration/approve", team_id=str(ids["approved"][0]), reason="short a rifle")
    (_, text), = dms
    assert "back to awaiting approval" in text
    assert "gives up its place in the field until staff approve it again" in text
    assert "short a rifle" in text
