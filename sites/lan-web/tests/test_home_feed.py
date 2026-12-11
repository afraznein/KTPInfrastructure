"""/api/home is the static home page's live part: the teams /teams lists, the same
places count against the cap, and the latest news. Nothing a visitor cannot already
read on /teams or /announcements. Discord ids here are made up."""
import pytest

from app import home_feed
from test_team_registration import CAPTAIN, NEW, OLD, cfg, register, sdb, sign_in  # noqa: F401

NEW_TEAM = "INSERT INTO lan_teams (edition, name, tag, seed) VALUES (?, ?, ?, ?)"
NEWS = """CREATE TABLE lan_announcements (
  id INTEGER PRIMARY KEY AUTOINCREMENT, edition TEXT, title TEXT, body TEXT,
  posted_at TEXT, edited_at TEXT, posted_by INTEGER);"""


@pytest.fixture(autouse=True)
def _fresh():
    home_feed.forget()
    yield
    home_feed.forget()


@pytest.fixture
def field(client, sdb, cfg, monkeypatch):  # noqa: F811
    """Two staff-added teams (seeded in reverse name order), a registration
    waiting for approval, a past edition's team and post, and a cap of 12."""
    cfg(team_cap=12)
    from app import config, registration
    monkeypatch.setattr(config, "settings", registration.settings)
    sdb.conn.executescript(NEWS)
    a = sdb.execute(NEW_TEAM, (NEW, "dicE", "", 2))
    b = sdb.execute(NEW_TEAM, (NEW, "Best Buds", "bb", 1))
    sdb.execute(NEW_TEAM, (OLD, "Old team", "", 1))
    sdb.execute("INSERT INTO lan_players (edition, team_id, discord_id, display_name, is_captain) "
                "VALUES (?, ?, ?, ?, 1)", (NEW, a, 901, "Hopper"))
    sign_in(client, CAPTAIN, "cap")
    assert register(client, name="Waiting").status_code == 303
    client.cookies.clear()
    return {"dice": a, "buds": b}


def _post(sdb, ed, title, at):
    sdb.execute("INSERT INTO lan_announcements (edition, title, body, posted_at) VALUES (?, ?, ?, ?)",
                (ed, title, "text", at))


def test_teams_and_the_count_match_what_teams_shows(client, sdb, field):
    r = client.get("/api/home")
    assert r.status_code == 200
    j = r.json()
    assert (j["taken"], j["cap"], j["left"], j["pending"]) == (3, 12, 9, 1)
    assert [t["name"] for t in j["teams"]] == ["Best Buds", "dicE"]
    assert j["teams"][0] == {"name": "Best Buds", "tag": "bb", "url": f"/team/{field['buds']}"}
    assert j["teams"][1]["tag"] is None
    # The same places left /teams prints; /teams counts only listed teams as confirmed.
    assert "2 of 12 places confirmed, 1 waiting for approval, 9 left." in client.get("/teams").text


def test_it_carries_names_only_never_a_roster_or_the_waiting_team(client, sdb, field):
    raw = client.get("/api/home").text
    for absent in ("Hopper", "Waiting", "Old team", "discord", "steam", "captain", "players"):
        assert absent not in raw, absent


def test_no_cap_means_no_places_left(client, sdb, cfg, field):
    cfg(team_cap=None)
    j = client.get("/api/home").json()
    assert (j["taken"], j["cap"], j["left"]) == (3, None, None)


def test_news_is_the_latest_three_of_this_edition_with_a_link(client, sdb, field):
    assert client.get("/api/home").json()["news"] == []
    home_feed.forget()
    for i, at in enumerate(["2027-01-05 18:00:00", "2027-02-01 18:00:00",
                            "2027-03-01 18:00:00", "2027-04-01 18:00:00"]):
        _post(sdb, NEW, f"Post {i}", at)
    _post(sdb, OLD, "Last year's post", "2027-05-01 18:00:00")
    news = client.get("/api/home").json()["news"]
    assert [n["title"] for n in news] == ["Post 3", "Post 2", "Post 1"]
    assert news[0]["url"] == "/announcements#a4"
    assert news[0]["date"] and "," not in news[0]["date"]


def test_a_signed_out_answer_is_briefly_shareable(client, sdb, field):
    r = client.get("/api/home")
    assert r.headers["cache-control"] == f"public, max-age={home_feed.TTL_SECONDS * 2}"
    assert r.headers["vary"] == "Cookie"


def test_a_signed_in_answer_is_never_shared(client, sdb, field):
    sign_in(client, CAPTAIN, "cap")
    r = client.get("/api/home")
    assert r.status_code == 200
    assert "public" not in r.headers["cache-control"]


def test_the_answer_is_held_briefly_then_read_again(client, sdb, field):
    first = home_feed.snapshot(now=1000.0)
    sdb.execute(NEW_TEAM, (NEW, "Late", "", 3))
    assert home_feed.snapshot(now=1000.0 + home_feed.TTL_SECONDS - 1) is first
    again = home_feed.snapshot(now=1000.0 + home_feed.TTL_SECONDS)
    assert again["taken"] == 4 and "Late" in [t["name"] for t in again["teams"]]


def test_a_failed_read_is_a_503_and_not_held(client, monkeypatch):
    def down():
        raise RuntimeError("db down")
    monkeypatch.setattr(home_feed, "build", down)
    r = client.get("/api/home")
    assert r.status_code == 503
    assert r.headers["cache-control"] == "no-store"
    assert home_feed._held == {}
