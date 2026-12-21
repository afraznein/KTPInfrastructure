"""/watch: the match the main stream carries is named above it, and the newest
match reports are a click away."""
import re

import pytest

from app import match_reports, seeding
from app.routes import public
from conftest import sign_in
from test_checkin_and_watch import ME, STRANGER, group_match, watch  # noqa: F401  (fixture)


def bracket_row(mkey="QF1", station=1, a="Charlie", b="Delta"):
    return {"mkey": mkey, "station": station, "status": "live", "map": "flash", "team_a_id": 21,
            "team_b_id": 22, "a_name": a, "b_name": b, "score_a": 1, "score_b": 0}


@pytest.fixture
def stages(monkeypatch):
    by = {"PI1": {"label": "Play-in 1", "bracket": "upper", "stage": "PI"},
          "QF1": {"label": "Quarterfinal 1", "bracket": "upper", "stage": "QF"},
          "SF1": {"label": "Semifinal 1", "bracket": "upper", "stage": "SF"},
          "F": {"label": "Final", "bracket": "upper", "stage": "F"},
          "LS1": {"label": "Lower Semifinal 1", "bracket": "placement", "stage": "LS"}}
    monkeypatch.setattr(public.bkt, "active_by_key", lambda: by)
    return by


# ── which match heads the stream ──────────────────────────────────────────
def test_the_furthest_along_playoff_match_is_featured(client, watch, stages):
    watch["group"] = [group_match(station=5)]
    watch["bracket"] = [bracket_row("LS1", 1, "Echo", "Fox"), bracket_row("SF1", 3, "Golf", "Hotel"),
                        bracket_row("QF1", 2)]
    body = client.get("/watch/servers.json").json()
    assert body["featured"] == 3
    page = client.get("/watch").text
    head = re.search(r'id="bcast-feature".*?</div>', page, re.S).group(0)
    assert "hidden" not in head.split(">", 1)[0]
    assert "On the stream now: Semifinal 1, flash, Server 3" in head and "Golf" in head and "Hotel" in head


def test_several_group_matches_feature_none_until_staff_pin_one(client, watch, fake_db):
    watch["group"] = [group_match(station=2), group_match(station=4)]
    assert client.get("/watch/servers.json").json()["featured"] is None
    head = re.search(r'<div class="bcast-feature"[^>]*>', client.get("/watch").text).group(0)
    assert "hidden" in head


def test_a_single_live_match_is_the_stream(client, watch):
    watch["group"] = [group_match(station=2)]
    assert client.get("/watch/servers.json").json()["featured"] == 2


def test_a_pinned_server_wins_while_its_match_is_live(client, watch, fake_db, stages):
    fake_db.rules.insert(0, ("SELECT v FROM lan_settings", lambda p: {"v": "4"} if
                             p[0].startswith("featured_server:") else None))
    watch["group"] = [group_match(station=4)]
    watch["bracket"] = [bracket_row("F", 1, "India", "Juliet")]
    assert client.get("/watch/servers.json").json()["featured"] == 4
    watch["group"] = []
    public._hud_cache["until"] = 0.0
    # nothing live on the pinned server: the page falls back rather than showing a stale pin
    assert client.get("/watch/servers.json").json()["featured"] == 1


def test_featured_rule_by_itself():
    live = {2: {"rank": 0}, 5: {"rank": 0}}
    assert public.featured(live, None) is None
    assert public.featured(live, 5) == 5
    assert public.featured({**live, 1: {"rank": 3}}, None) == 1
    assert public.featured({}, 2) is None


def test_the_feed_names_each_servers_number(client, watch):
    servers = client.get("/watch/servers.json").json()["servers"]
    assert [s["server"] for s in servers] == list(range(1, public.DEFAULT_FEEDS + 1))


# ── staff set the pin ─────────────────────────────────────────────────────
@pytest.fixture
def staff(client, watch, fake_db):
    fake_db.rules.insert(0, ("FROM lan_admins ORDER BY added_at", [{"discord_id": ME, "label": "nein"}]))
    sign_in(client, ME)
    return client


def test_staff_pin_a_server_and_it_is_logged(client, staff, fake_db):
    r = client.post("/admin/stream/featured", data={"server": "3"}, follow_redirects=False)
    assert r.status_code == 303
    flat = [" ".join(sql.split()) + repr(p) for sql, p in fake_db.writes]
    assert any("INSERT INTO lan_settings" in w and "featured_server:" in w and "'3'" in w for w in flat)
    assert any("lan_admin_audit" in w and "featured_server" in w for w in flat)


def test_a_server_the_edition_does_not_have_is_refused(client, staff, fake_db):
    r = client.post("/admin/stream/featured", data={"server": "9"}, follow_redirects=False)
    assert r.status_code == 400 and fake_db.writes == []


def test_only_staff_pin(client, watch, fake_db):
    sign_in(client, STRANGER)
    r = client.post("/admin/stream/featured", data={"server": "3"}, follow_redirects=False)
    assert r.status_code in (401, 403) and fake_db.writes == []


# ── match reports on the watch page ───────────────────────────────────────
def test_the_newest_reports_are_listed_newest_first(client, watch, monkeypatch):
    rows = [{"match_key": f"m{i}", "edition": public.settings.edition, "team_a": f"A{i}",
             "team_b": f"B{i}", "map_name": "dod_anzio", "day": "sat", "released_at": "x"} for i in range(8)]
    rows.append({**rows[0], "match_key": "old", "edition": "an-earlier-edition", "team_a": "Past"})
    monkeypatch.setattr(match_reports, "listing", lambda staff, published: rows)
    page = client.get("/watch").text
    found = re.findall(r'href="/reports/(\w+)/">(A\d) vs', page)
    assert [k for k, _ in found] == ["m7", "m6", "m5", "m4", "m3", "m2"]
    assert "Past" not in page and '<span class="rl-map">anzio</span>' in page


def test_no_reports_yet_points_at_the_reports_page(client, watch):
    # the listing read fails in this fixture: the page says where reports appear, and stays up
    page = client.get("/watch").text
    assert "post the night after each day" in page and 'href="http://testserver/reports/"' in page
