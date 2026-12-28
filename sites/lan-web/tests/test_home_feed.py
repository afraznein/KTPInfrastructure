"""/api/home is the static home page's live part: the teams /teams lists, the same
places count against the cap, and the latest news. Nothing a visitor cannot already
read on /teams or /announcements. Discord ids here are made up."""
import datetime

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


# ── the event facts staff set on the Edition and terms pages ─────────────
def _edition(sdb, **kw):
    cols = ", ".join(["edition", *kw])
    sdb.execute(f"INSERT INTO lan_editions ({cols}) VALUES ({', '.join('?' * (len(kw) + 1))})",
                (NEW, *kw.values()))


def _term(sdb, name, value):
    sdb.execute("INSERT INTO lan_settings (k, v) VALUES (?, ?)", (f"terms:{NEW}:{name}", value))


def test_staff_set_facts_reach_the_home_page(client, sdb, field):
    _edition(sdb, starts_on="2027-07-16", ends_on="2027-07-18", venue_name="TAP Esports Center",
             venue_address="924 Cherry St, Philadelphia, PA", timezone="America/New_York")
    _term(sdb, "entry_fee", "$300 per team")
    _term(sdb, "closes", "2027-07-01T03:59:00+00:00")
    _term(sdb, "team_cap", "14")
    _term(sdb, "roster_max", "8")
    j = client.get("/api/home").json()
    assert j["cap"] == 14
    assert j["event"] == {
        "dates": "16\u201318 July 2027", "starts_on": "2027-07-16", "ends_on": "2027-07-18",
        "first_match": "Round 1 starts Friday at 7:00 PM. Times can still move.",
        "venue": "TAP Esports Center", "address": "924 Cherry St, Philadelphia, PA",
        "entry_fee": "$300 per team", "closes_at": "2027-07-01T03:59:00+00:00",
        # 23:59 on the venue's clock is still the 30th there.
        "closes": "30 June 2027", "roster_max": 8}


def test_a_staff_edit_shows_once_the_held_answer_expires(client, sdb, field):
    assert client.get("/api/home").json()["event"]["dates"] is None
    _edition(sdb, starts_on="2027-07-16", ends_on="2027-07-18")
    home_feed.forget()
    assert client.get("/api/home").json()["event"]["dates"] == "16\u201318 July 2027"


def test_nothing_set_leaves_every_fact_to_the_built_page(client, sdb, field):
    ev = client.get("/api/home").json()["event"]
    assert {k: v for k, v in ev.items() if k != "roster_max"} == dict.fromkeys(
        ("dates", "starts_on", "ends_on", "first_match", "venue", "address", "entry_fee",
         "closes_at", "closes"))


def test_an_unreadable_close_date_is_left_out_not_an_error(client, sdb, field):
    _term(sdb, "closes", "next tuesday")
    r = client.get("/api/home")
    assert r.status_code == 200 and r.json()["event"]["closes"] is None


def test_an_unreadable_edition_record_still_answers(client, sdb, field):
    sdb.conn.execute("DROP TABLE lan_editions")
    r = client.get("/api/home")
    assert r.status_code == 200
    assert r.json()["event"]["dates"] is None and r.json()["teams"]


def test_the_venue_is_never_printed_twice(client, sdb, field):
    _edition(sdb, venue_name="TAP Esports Center, Philadelphia: Chinatown",
             venue_address="Chinatown: 924 Cherry St, Philadelphia, PA 19107")
    ev = client.get("/api/home").json()["event"]
    assert ev["venue"] == "TAP Esports Center, Philadelphia: Chinatown"
    assert ev["address"] == "924 Cherry St, Philadelphia, PA 19107"
    assert (ev["venue"] + " " + ev["address"]).count("Chinatown") == 1


@pytest.mark.parametrize("name, address, left", [
    ("TAP Esports Center", "924 Cherry St, Philadelphia", "924 Cherry St, Philadelphia"),
    ("TAP (Chinatown)", "chinatown, 924 Cherry St", "924 Cherry St"),
    ("TAP, Chinatown", "Chinatown", ""),
    ("", "924 Cherry St", "924 Cherry St"),
    ("Stadium", "St, 1 Main", "St, 1 Main"),
    # Only leading parts go: a city later in the address stays.
    ("TAP Philadelphia", "924 Cherry St, Philadelphia", "924 Cherry St, Philadelphia"),
])
def test_address_after(name, address, left):
    assert home_feed.address_after(name, address) == left


@pytest.mark.parametrize("first, last, text", [
    ("2027-07-16", "2027-07-18", "16\u201318 July 2027"),
    ("2027-07-16", None, "16 July 2027"),
    ("2027-07-16", "2027-07-15", "16 July 2027"),
    ("2027-07-31", "2027-08-02", "31 July \u2013 2 August 2027"),
    ("2027-12-31", "2028-01-02", "31 December 2027 \u2013 2 January 2028"),
    (None, "2027-07-18", None),
])
def test_date_span(first, last, text):
    d = lambda v: datetime.date.fromisoformat(v) if v else None
    assert home_feed.date_span(d(first), d(last)) == text


def test_an_edition_lookup_that_throws_leaves_out_only_the_event(client, sdb, field, monkeypatch):
    def broken(*a, **kw):
        raise ValueError("bad timezone")
    monkeypatch.setattr(home_feed.terms_mod, "edition_record", broken)
    r = client.get("/api/home")
    assert r.status_code == 200
    j = r.json()
    assert j["event"] is None
    assert j["teams"] and j["taken"] == 3
