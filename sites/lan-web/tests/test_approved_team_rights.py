"""Photo and demo uploads, award votes and free agents' Discord handles belong
to players on a team staff approved, not to anyone who filled in the form."""
import io
import zipfile
from dataclasses import replace

import pytest

from app import auth, uploads
from app.config import settings
from app.routes import demo_routes, extras_routes
from conftest import sign_in
from test_free_agents import cfg, list_me, sdb  # noqa: F401  (fixtures)
from test_team_registration import ADMIN, CAPTAIN, PLAYER, post, register
from test_team_registration import sign_in as switch_user

DID = 218890328273321984
STAFF = 999888777666555444
JSON = {"Accept": "application/json"}
DEM = uploads.DEMO_MAGIC + b"\x00\x00" + b"\x05\x00\x00\x00" + b"x" * 64


def _ident(registered_by=None, approved_at=None, captain=0):
    return {"player_id": 1, "discord_id": DID, "discord_name": "p", "display_name": "p",
            "steam_id": "STEAM_0:0:1", "is_captain": captain, "team_id": 3,
            "team_name": "T", "team_tag": "T", "seed": None,
            "registered_by": registered_by, "approved_at": approved_at}


PENDING = _ident(registered_by=DID)
APPROVED = _ident(registered_by=DID, approved_at="2027-01-02 03:04:05")
STAFF_ADDED = _ident()


def _png() -> bytes:
    Image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (1, 2, 3)).save(buf, "PNG")
    return buf.getvalue()


def _zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(demo_routes, "settings", replace(settings, demo_dir=str(tmp_path / "d")))
    monkeypatch.setattr(extras_routes, "settings", replace(settings, photo_dir=str(tmp_path / "p")))
    return tmp_path


@pytest.fixture
def as_player(client, fake_db, dirs):
    """Sign in as a player whose roster row is the given one, under every limit."""
    def go(ident, demos=(0, 0)):
        fake_db.add("FROM lan_players p", ident)
        fake_db.add("FROM lan_photos WHERE uploaded_by", {"total": 0, "last_hour": 0})
        fake_db.add("FROM lan_demos d JOIN lan_teams t", {"total": demos[0], "last_hour": demos[1]})
        fake_db.add("SELECT is_open, kind FROM lan_awards WHERE id", {"is_open": 1, "kind": "player"})
        fake_db.rules.insert(0, ("CONCAT(p.display_name", [{"id": 2, "label": "on the ballot"}]))
        sign_in(client, DID)
        return client
    return go


def _photo(c):
    return c.post("/gallery/upload", files={"file": ("s.png", _png())}, headers=JSON)


def _demo(c, data=DEM, name="m.dem"):
    return c.post("/demos/upload", files={"file": (name, data)}, headers=JSON)


def _vote_api(c):
    return c.post("/api/awards/vote", json={"award_id": 7, "target_id": 2})


def _vote_form(c):
    return c.post("/awards/vote", data={"award_id": "7", "target_id": "2"},
                  headers=JSON, follow_redirects=False)


ROUTES = [_photo, _demo, _vote_api, _vote_form]


# ── the gate ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("call", ROUTES)
def test_a_player_on_an_unapproved_team_is_refused_and_nothing_is_written(call, as_player,
                                                                          fake_db, dirs):
    r = call(as_player(PENDING))
    assert r.status_code == 403
    assert "approve" in r.json()["detail"]
    assert fake_db.writes == []
    assert not any(p.is_file() for p in dirs.rglob("*"))


@pytest.mark.parametrize("call", ROUTES)
@pytest.mark.parametrize("ident", [APPROVED, STAFF_ADDED])
def test_a_player_on_an_approved_or_staff_added_team_is_allowed(call, ident, as_player, fake_db):
    r = call(as_player(ident))
    assert r.status_code in (200, 303), r.text
    assert fake_db.writes


@pytest.mark.parametrize("call", ROUTES)
def test_staff_keep_what_their_own_roster_row_gave_them(call, as_player, fake_db, monkeypatch):
    monkeypatch.setattr(auth, "settings", replace(settings, admin_discord_ids=frozenset({DID})))
    r = call(as_player(PENDING))
    assert r.status_code in (200, 303), r.text


def test_staff_with_no_roster_row_still_post_photos(client, fake_db, dirs, monkeypatch):
    monkeypatch.setattr(auth, "settings", replace(settings, admin_discord_ids=frozenset({STAFF})))
    fake_db.add("FROM lan_players p", None)
    sign_in(client, STAFF, "staff")
    assert _photo(client).json()["ok"]


def test_the_session_api_offers_a_pending_player_nothing_to_upload(as_player):
    body = as_player(PENDING).get("/api/session").json()
    assert body["linked"] is True
    assert (body["can_post_photos"], body["matches"], body["categories"]) == (False, [], [])


def test_the_session_api_offers_an_approved_player_uploads(as_player, fake_db, monkeypatch):
    monkeypatch.setattr(demo_routes.demos, "team_matches", lambda _t: [])
    from app.routes import api_routes
    monkeypatch.setattr(api_routes.demos, "team_matches", lambda _t: [])
    body = as_player(APPROVED).get("/api/session").json()
    assert body["can_post_photos"] is True and body["categories"]


# ── free agents' Discord handles ─────────────────────────────────────────
def test_only_an_approved_teams_captain_reads_free_agents_handles(client, sdb, cfg):
    switch_user(client, PLAYER, "wolfs_discord")
    assert list_me(client).status_code == 303
    switch_user(client, CAPTAIN, "cap")
    assert register(client).status_code == 303
    assert "wolfs_discord" not in client.get("/free-agents").text

    tid = sdb.one("SELECT id FROM lan_teams")["id"]
    switch_user(client, ADMIN, "staff")
    assert "wolfs_discord" in client.get("/free-agents").text      # staff unchanged
    assert post(client, "/admin/registration/approve", team_id=str(tid),
                approve="1").status_code == 303
    switch_user(client, CAPTAIN, "cap")
    assert "wolfs_discord" in client.get("/free-agents").text


# ── demo limits ──────────────────────────────────────────────────────────
def test_the_hourly_demo_limit_refuses_before_reading_the_file(as_player, fake_db, dirs):
    r = _demo(as_player(APPROVED, demos=(3, demo_routes.DEMOS_PER_HOUR)))
    assert r.status_code == 429
    assert fake_db.writes == [] and not any(p.is_file() for p in dirs.rglob("*"))


def test_the_per_account_demo_cap_refuses(as_player, fake_db):
    r = _demo(as_player(APPROVED, demos=(demo_routes.DEMOS_PER_ACCOUNT, 0)))
    assert r.status_code == 429 and fake_db.writes == []


def test_one_under_each_demo_limit_is_allowed(as_player):
    c = as_player(APPROVED, demos=(demo_routes.DEMOS_PER_ACCOUNT - 1,
                                   demo_routes.DEMOS_PER_HOUR - 1))
    assert _demo(c).status_code == 200


def test_the_demo_count_is_the_uploaders_own_in_this_edition(as_player, fake_db):
    seen = []
    c = as_player(APPROVED)
    fake_db.rules.insert(0, ("FROM lan_demos d JOIN lan_teams t",
                             lambda p: seen.append(p) or {"total": 0, "last_hour": 0}))
    _demo(c)
    assert seen == [(DID, settings.edition)]


def test_staff_skip_the_demo_limits(client, fake_db, dirs, monkeypatch):
    monkeypatch.setattr(auth, "settings", replace(settings, admin_discord_ids=frozenset({DID})))
    fake_db.add("FROM lan_players p", APPROVED)
    fake_db.add("FROM lan_demos d JOIN lan_teams t",
                {"total": demo_routes.DEMOS_PER_ACCOUNT, "last_hour": demo_routes.DEMOS_PER_HOUR})
    sign_in(client, DID)
    assert _demo(client).status_code == 200


# ── what counts as a demo ────────────────────────────────────────────────
def test_a_real_demo_is_zipped_and_stored(as_player, dirs):
    assert _demo(as_player(APPROVED)).json()["ok"]
    assert zipfile.ZipFile(dirs / "d" / "000001.zip").read("m.dem") == DEM


def test_a_zip_holding_only_demos_is_stored_as_it_came(as_player, dirs):
    data = _zip({"a.dem": DEM, "b.dem": DEM})
    assert _demo(as_player(APPROVED), data, "match.zip").json()["ok"]
    assert (dirs / "d" / "000001.zip").read_bytes() == data


@pytest.mark.parametrize("data,name", [
    (b"MZ\x90\x00 not a demo at all", "m.dem"),
    (b"<html><script>alert(1)</script></html>", "m.dem"),
    (b"plain bytes named like an archive", "m.zip"),
    (_zip({"a.dem": DEM, "setup.exe": b"MZ\x90\x00"}), "m.zip"),
    (_zip({"readme.txt": b"hello"}), "m.zip"),
    (_zip({}), "m.zip"),
    (_zip({f"{i}.dem": DEM for i in range(uploads.ZIP_MEMBERS_MAX + 1)}), "m.zip"),
    (b"PK\x03\x04 truncated", "m.zip"),
], ids=["exe-named-dem", "html-named-dem", "text-named-zip", "zip-with-a-stowaway",
        "zip-without-a-demo", "empty-zip", "too-many-members", "truncated-zip"])
def test_anything_else_is_refused_and_never_stored(data, name, as_player, fake_db, dirs):
    r = _demo(as_player(APPROVED), data, name)
    assert r.status_code == 400
    assert fake_db.writes == []
    assert not any(p.is_file() for p in dirs.rglob("*"))


def test_the_gallery_page_tells_a_pending_player_why_there_is_no_form(as_player, fake_db):
    fake_db.add("FROM lan_photos ph", [])
    fake_db.add("FROM lan_settings", None)
    page = as_player(PENDING).get("/gallery").text
    assert 'id="photoform"' not in page
    assert "once staff approve your team" in page
