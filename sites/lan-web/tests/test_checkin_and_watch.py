"""Staff check a player in on their behalf (G16); the watch page lists one feed
per server of the edition (G12) and shows what is live on each (DW-19)."""
import re

import pytest

from app import bracket, on_now, seeding, terms
from app.routes import public
from conftest import sign_in

ME = 218890328273321984
STRANGER = 999000111222333444


# ── G16: staff check-in ──────────────────────────────────────────────────
@pytest.fixture
def desk(client, fake_db):
    fake_db.players = {7: {"id": 7, "display_name": "rifle", "checked_in_at": None}}
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": ME, "label": "nein"}])
    fake_db.add("SELECT id, display_name, checked_in_at, team_id FROM lan_players WHERE id=%s AND edition=%s",
                lambda p: fake_db.players.get(p[0]))
    return fake_db


def staff_post(client, **data):
    sign_in(client, ME)
    return client.post("/admin/checkin/player", data=data, follow_redirects=False)


def audit_rows(fdb):
    return [p for sql, p in fdb.writes if sql.startswith("INSERT INTO lan_admin_audit")]


def test_staff_check_a_player_in_and_it_is_logged_in_one_transaction(client, desk):
    r = staff_post(client, player_id="7")
    assert r.status_code == 303
    [txn] = desk.txns
    assert txn[0].startswith("UPDATE lan_players SET checked_in_at=%s WHERE id=%s AND edition=%s")
    [row] = audit_rows(desk)
    assert (row[0], row[2], row[3], row[4], row[5]) == (ME, "checkin_staff", "player:7", "out", "in")


def test_staff_take_a_player_back_off(client, desk):
    desk.players[7]["checked_in_at"] = "2027-06-12 18:00:00"
    assert staff_post(client, player_id="7", undo="1").status_code == 303
    assert desk.writes[0][0].startswith("UPDATE lan_players SET checked_in_at=NULL")
    assert audit_rows(desk)[0][2] == "checkin_staff_undo"


@pytest.mark.parametrize("state,undo", [(None, "1"), ("2027-06-12 18:00:00", "")])
def test_asking_for_the_state_a_player_is_already_in_records_nothing(client, desk, state, undo):
    desk.players[7]["checked_in_at"] = state
    assert staff_post(client, player_id="7", undo=undo).status_code == 303
    assert desk.writes == []


@pytest.mark.parametrize("pid", ["", "nope", "8"])
def test_an_unknown_player_is_a_400(client, desk, pid):
    assert staff_post(client, player_id=pid).status_code == 400 and desk.writes == []


def test_only_staff_check_someone_else_in(client, desk):
    desk.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    sign_in(client, STRANGER)
    r = client.post("/admin/checkin/player", data={"player_id": "7"}, follow_redirects=False)
    assert r.status_code == 403 and desk.writes == []


def test_the_board_offers_staff_a_button_per_player(client, desk, monkeypatch):
    desk.add("SELECT id, name, tag, checked_in_at, registered_by, approved_at FROM lan_teams WHERE", [{"id": 3, "name": "Tourist",
                                                                          "tag": "TRS", "checked_in_at": None}])
    desk.add("SELECT id, display_name, is_captain, is_sub, checked_in_at FROM lan_players WHERE team_id",
             [{"id": 7, "display_name": "rifle", "is_captain": 0, "checked_in_at": None}])
    desk.add("WHERE checked_in_at IS NOT NULL AND edition", [])
    desk.add("SELECT v FROM lan_settings", None)
    desk.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    sign_in(client, ME)
    page = client.get("/checkin").text
    assert 'action="http://testserver/admin/checkin/player"' in page and 'value="7"' in page
    client.cookies.clear()
    assert "/admin/checkin/player" not in client.get("/checkin").text


# ── G12 / DW-19: the watch page ──────────────────────────────────────────
@pytest.fixture
def watch(fake_db, monkeypatch):
    state = {"servers": None, "published": True, "group": [], "bracket": []}
    fake_db.add("FROM lan_editions WHERE edition=%s",
                lambda p: {**{c: None for c in terms.EDITION_COLUMNS}, "server_count": state["servers"]})
    fake_db.add("SELECT v FROM lan_settings", None)
    fake_db.add("FROM lan_admins ORDER BY added_at", [])
    monkeypatch.setattr(seeding, "is_published", lambda flag, ed=None: state["published"])
    # What on_now found under way; how it finds it is test_watch_match_under_way.py.
    monkeypatch.setattr(on_now, "current", lambda now=None: [
        *({"kind": on_now.GROUP, "row": m} for m in state["group"]),
        *({"kind": on_now.PLAYOFF, "row": m} for m in state["bracket"])])
    monkeypatch.setattr(bracket, "active_by_key", lambda: {"QF1": {"label": "Quarterfinal 1"}})
    monkeypatch.setattr(public, "_fetch_hud_servers", lambda: {})
    monkeypatch.setitem(public._hud_cache, "until", 0.0)
    return state


def group_match(station=2):
    return {"id": 1, "round": 3, "station": station, "map": "anzio", "status": "pending",
            "team_a_id": 11, "team_b_id": 12, "a_name": "Alpha", "b_name": "Bravo",
            "score_a": 2, "score_b": 1}


def test_with_no_server_count_the_lan_box_feeds_stand(client, watch):
    feeds = client.get("/watch/servers.json").json()["servers"]
    assert [f["connect"] for f in feeds] == [f"74.91.112.242:{28020 + i}" for i in range(public.DEFAULT_FEEDS)]
    assert public.DEFAULT_FEEDS == 7


def test_the_feeds_follow_the_editions_server_count(client, watch):
    watch["servers"] = 3
    feeds = client.get("/watch/servers.json").json()["servers"]
    assert [f["name"] for f in feeds] == ["KTP LAN 1", "KTP LAN 2", "KTP LAN 3"]
    page = client.get("/watch").text
    assert page.count('class="feed-card"') == 3 and "28023" not in page


def test_watch_leads_with_the_main_stream_and_plain_names(client, watch):
    page = client.get("/watch").text.split("<main", 1)[1]
    assert page.index("Main stream") < page.index("Watch from inside a server") < page.index('class="feed-card"')
    assert "Join as spectator" in page
    for old in ("Tune In", "TUNE IN", "transmission", "field feed", "FIELD NOTE", "Copy Cmd"):
        assert old not in page, old
    head = re.search(r"<thead>(.*?)</thead>", page, re.S).group(1)
    assert [h for h in re.findall(r"<th[^>]*>([^<]*)<", head) if h] == ["Server", "Match", "Score", "Spectators"]


def test_each_feed_shows_the_match_under_way_on_its_server(client, watch):
    watch["group"] = [group_match(), group_match(station=None)]
    watch["bracket"] = [{"mkey": "QF1", "station": 1, "status": "live", "map": None, "team_a_id": 21,
                         "team_b_id": 22, "a_name": "Charlie", "b_name": "Delta",
                         "score_a": 0, "score_b": 1}]
    feeds = {f["name"]: f["match"] for f in client.get("/watch/servers.json").json()["servers"]}
    assert feeds["KTP LAN 2"]["label"] == "Round 3"
    assert (feeds["KTP LAN 2"]["a"]["name"], feeds["KTP LAN 2"]["a"]["score"]) == ("Alpha", 2)
    assert feeds["KTP LAN 2"]["a"]["url"].endswith("/team/11")
    assert feeds["KTP LAN 1"]["label"] == "Quarterfinal 1" and feeds["KTP LAN 1"]["b"]["score"] == 1
    assert feeds["KTP LAN 4"] is None and feeds["KTP LAN 3"] is None
    page = client.get("/watch").text
    assert 'href="/team/11">Alpha</a>' in page and "Round 3, anzio" in page


def test_the_cached_feed_carries_no_host_from_the_request_that_filled_it(client, watch):
    watch["group"] = [group_match()]
    first = client.get("/watch/servers.json", headers={"Host": "attacker.invalid"}).json()
    assert first["servers"][1]["match"]["a"]["url"] == "/team/11"
    served = client.get("/watch/servers.json").text
    assert "/team/11" in served and "attacker.invalid" not in served   # control: same cached feed


def test_an_unpublished_schedule_shows_nothing_live(client, watch):
    watch["published"] = False
    watch["group"] = [group_match()]
    feeds = client.get("/watch/servers.json").json()["servers"]
    assert all(f["match"] is None for f in feeds)
    assert "Alpha" not in client.get("/watch").text


def test_the_board_is_read_once_per_few_seconds_whoever_is_watching(client, watch, monkeypatch):
    reads = []
    monkeypatch.setattr(public, "watch_feeds", lambda: reads.append(1) or [])
    for _ in range(4):
        client.get("/watch/servers.json")
    assert reads == [1]
