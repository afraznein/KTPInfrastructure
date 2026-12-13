"""/team/<id> and /veto/<key> need a real team and a real pairing to render, so
the redesign's route sweep could only reach them as 404s. These seed both with
synthetic rows and check they render on the property base with their data.
Discord ids are synthetic and no SteamID appears."""
import pytest

from app import db
from app.routes import public
from conftest import sign_in

CAPTAIN = 100000000000000101
STRANGER = 100000000000000202

TEAM = {"id": 7, "name": "Fixture Rangers", "tag": "FXR", "seed": 2, "edition": "test",
        "registered_by": None, "approved_at": None}
OPPONENT = {"id": 9, "name": "Synthetic Fusiliers", "tag": "SYN"}
MKEY = "QF1"   # a best-of-3 key every layout carries


class Seeded:
    """Answers by SQL substring; anything unmatched reads as empty, which is how
    a page with no data for that panel looks."""

    def __init__(self):
        self.one, self.all = [], []
        self.writes = []

    def query_one(self, sql, params=None):
        flat = " ".join(sql.split())
        return next((v(params) if callable(v) else v for n, v in self.one if n in flat), None)

    def query_all(self, sql, params=None):
        flat = " ".join(sql.split())
        return next((v(params) if callable(v) else v for n, v in self.all if n in flat), [])

    def execute(self, sql, params=None):
        self.writes.append(sql)
        return 0

    def execute_all(self, statements):
        self.writes.extend(s for s, _ in statements)
        return 0


@pytest.fixture
def seeded(monkeypatch):
    s = Seeded()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(s, fn))
    # A veto needs a pool, and an edition with none recorded now offers none.
    from app import schedule
    monkeypatch.setattr(schedule, "map_pool", lambda: list(schedule.COMP_MAPS))
    return s


def _setting(values):
    """Keyed by the bare name, so a per-edition row ('name:<edition>') answers too."""
    def lookup(params):
        name = params[0].split(":")[0] if params else None
        return {"v": values[name]} if name in values else None
    return lookup


@pytest.fixture
def team_page(seeded, monkeypatch):
    seeded.one.append(("FROM lan_teams WHERE id=",
                       lambda params: TEAM if params and params[0] == TEAM["id"] else None))
    seeded.one.append(("FROM lan_settings", _setting({"schedule_sat_published": "1",
                                                       "schedule_sun_published": "1"})))
    seeded.all.append(("FROM lan_players WHERE team_id", [
        {"display_name": "fixture_cpt", "is_captain": 1},
        {"display_name": "fixture_rifle", "is_captain": 0}]))
    monkeypatch.setattr(public.sched, "team_schedule", lambda tid: [
        {"round": 1, "time": "10:00", "opponent": OPPONENT["name"], "opp_tag": OPPONENT["tag"],
         "our_score": 2, "opp_score": 1, "result": "W", "station": 3, "map": "anzio",
         "status": "final"}])
    monkeypatch.setattr(public.bkt, "team_bracket", lambda tid: [
        {"label": "Quarterfinal 1", "best_of": 3, "opponent": None, "our_score": None,
         "opp_score": None, "result": None, "station": None, "map": None, "time": None,
         "status": "pending"}])
    return seeded


def _on_the_property_base(text):
    assert 'data-base="property"' in text and 'data-surface="public"' in text
    assert "property.css" in text and "site.css" in text
    assert "dossier.css" not in text and "lan-extra.css" not in text


def test_team_page_renders_its_roster_and_matches_on_the_property_base(client, team_page):
    r = client.get(f"/team/{TEAM['id']}")
    assert r.status_code == 200
    _on_the_property_base(r.text)
    assert f"<h1>{TEAM['name']}" in r.text
    assert "fixture_cpt" in r.text and "fixture_rifle" in r.text
    assert OPPONENT["name"] in r.text and "Server 3" in r.text and 'class="tm-w">Won<' in r.text
    assert "Seed 2, 1 win, 0 losses in the group stage." in r.text
    assert "Quarterfinal 1" in r.text


def test_team_page_hides_matches_until_published(client, team_page):
    team_page.one.insert(0, ("FROM lan_settings", None))
    r = client.get(f"/team/{TEAM['id']}")
    assert r.status_code == 200 and "fixture_cpt" in r.text
    assert OPPONENT["name"] not in r.text
    assert "Staff are finalising the schedule." in r.text


def test_an_unknown_team_is_still_a_404(client, seeded):
    # control: the render tests above pass because of the seeded row, not a page that ignores the id
    assert client.get("/team/12345").status_code == 404


@pytest.fixture
def veto_page(seeded):
    seeded.one.append(("FROM lan_bracket b", {
        "team_a_id": TEAM["id"], "team_b_id": OPPONENT["id"],
        "a_name": TEAM["name"], "b_name": OPPONENT["name"]}))
    seeded.one.append(("FROM lan_settings", _setting({
        "schedule_sun_published": "1",
        "playoff_seeds": '{"1": %d, "2": %d}' % (TEAM["id"], OPPONENT["id"])})))
    seeded.all.append(("FROM lan_veto", [
        {"step_no": 0, "actor": "TS", "action": "ban", "map": "anzio", "side": None,
         "by_discord": CAPTAIN}]))
    seeded.one.append(("FROM lan_players p JOIN lan_teams t", lambda params: (
        {"player_id": 1, "discord_id": CAPTAIN, "discord_name": "cap", "display_name": "fixture_cpt",
         "steam_id": None, "is_captain": 1, "team_id": OPPONENT["id"], "team_name": OPPONENT["name"],
         "team_tag": OPPONENT["tag"], "seed": 3} if params and params[0] == CAPTAIN else None)))
    return seeded


def test_veto_page_renders_the_pairing_and_board_on_the_property_base(client, veto_page):
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200
    _on_the_property_base(r.text)
    assert 'class="chapter-title"' in r.text and "Quarterfinal 1" in r.text
    assert TEAM["name"] in r.text and OPPONENT["name"] in r.text
    assert "harrington" in r.text and "anzio" in r.text
    assert "Ban harrington" not in r.text        # a spectator gets no controls


def test_the_captain_on_the_clock_gets_the_ban_controls(client, veto_page):
    sign_in(client, CAPTAIN, "cap")
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200
    _on_the_property_base(r.text)
    assert "Ban harrington" in r.text and "Ban anzio" not in r.text


def test_an_unpublished_veto_shows_no_pairing(client, veto_page):
    veto_page.one.insert(0, ("FROM lan_settings", None))
    sign_in(client, STRANGER)
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200 and "Quarterfinal 1" in r.text
    assert OPPONENT["name"] not in r.text


def test_an_unknown_veto_key_is_still_a_404(client, seeded):
    assert client.get("/veto/NOPE").status_code == 404


def test_with_no_pool_the_veto_says_so_and_refuses_a_ban(client, veto_page, monkeypatch):
    from app import schedule, veto
    monkeypatch.setattr(schedule, "map_pool", lambda: [])
    sign_in(client, CAPTAIN, "cap")
    r = client.get(f"/veto/{MKEY}")
    assert r.status_code == 200 and 'id="pool-unset"' in r.text
    assert "harrington" not in r.text and "Ban " not in r.text
    with pytest.raises(ValueError, match="not been announced"):
        veto.act(MKEY, CAPTAIN, "harrington", None)
