"""Who may post to the public gallery, how much, and what counts as a photo."""
import io
from dataclasses import replace

import pytest

from app import auth, common
from app.config import settings
from app.routes import extras_routes
from conftest import sign_in

PLAYER = 218890328273321984
STRANGER = 111222333444555666
STAFF = 999888777666555444
IDENT = {"player_id": 1, "discord_id": PLAYER, "discord_name": "p", "display_name": "p",
         "steam_id": "STEAM_0:0:1", "is_captain": 0, "team_id": 3,
         "team_name": "T", "team_tag": "T", "seed": 1}
JSON = {"Accept": "application/json"}


def _png() -> bytes:
    Image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (1, 2, 3)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def photo_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(extras_routes, "settings", replace(settings, photo_dir=str(tmp_path)))
    return tmp_path


@pytest.fixture
def staff(monkeypatch):
    monkeypatch.setattr(auth, "settings", replace(settings, admin_discord_ids=frozenset({STAFF})))


def _post(client, data, name="shot.png"):
    return client.post("/gallery/upload", files={"file": (name, data)}, headers=JSON)


def _roster(fake_db, ident, total=0, last_hour=0):
    fake_db.add("FROM lan_players p", ident)
    fake_db.add("FROM lan_photos WHERE uploaded_by", {"total": total, "last_hour": last_hour})


def test_a_signed_in_stranger_cannot_post(client, fake_db, photo_dir):
    _roster(fake_db, None)
    sign_in(client, STRANGER, "spectator")
    r = _post(client, _png())
    assert r.status_code == 403
    assert not any(w[0].startswith("INSERT INTO lan_photos") for w in fake_db.writes)


def test_a_rostered_player_can_post(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    assert _post(client, _png()).json()["ok"]


def test_staff_post_without_a_roster_row_and_skip_the_limits(client, fake_db, photo_dir, staff):
    fake_db.add("FROM lan_players p", None)   # no lan_photos rule: the limit query must not run
    sign_in(client, STAFF, "staff")
    assert _post(client, _png()).json()["ok"]


def test_the_hourly_limit_refuses_before_reading_the_file(client, fake_db, photo_dir):
    _roster(fake_db, IDENT, total=3, last_hour=extras_routes.PHOTOS_PER_HOUR)
    sign_in(client, PLAYER)
    assert _post(client, _png()).status_code == 429
    assert fake_db.writes == []


def test_the_account_quota_refuses(client, fake_db, photo_dir):
    _roster(fake_db, IDENT, total=extras_routes.PHOTOS_PER_ACCOUNT, last_hour=0)
    sign_in(client, PLAYER)
    assert _post(client, _png()).status_code == 429


def test_one_under_each_limit_is_allowed(client, fake_db, photo_dir):
    _roster(fake_db, IDENT, total=extras_routes.PHOTOS_PER_ACCOUNT - 1,
            last_hour=extras_routes.PHOTOS_PER_HOUR - 1)
    sign_in(client, PLAYER)
    assert _post(client, _png()).status_code == 200


def test_bytes_that_are_not_an_image_are_refused_and_not_stored(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    pytest.importorskip("PIL.Image")
    r = _post(client, b"<html><script>alert(1)</script></html>", "evil.png")
    assert r.status_code == 400
    assert fake_db.writes == []
    assert list(photo_dir.iterdir()) == []


def test_a_truncated_image_is_refused(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    assert _post(client, _png()[:40]).status_code == 400


def test_without_pillow_uploads_are_refused_not_waved_through(client, fake_db, photo_dir,
                                                               monkeypatch):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    monkeypatch.setattr(extras_routes.photos, "image_check", lambda _p: None)
    assert _post(client, _png()).status_code == 503
    assert fake_db.writes == []


def test_the_gallery_page_hides_the_form_from_a_stranger(client, fake_db):
    fake_db.add("FROM lan_players p", None)
    fake_db.add("FROM lan_photos ph", [])
    fake_db.add("FROM lan_settings", None)
    sign_in(client, STRANGER, "spectator")
    assert 'id="photoform"' not in client.get("/gallery").text


class _Req:
    def __init__(self, headers, host="127.0.0.1"):
        self.headers = headers
        self.client = type("C", (), {"host": host})()


def test_client_ip_prefers_the_proxy_set_real_ip():
    req = _Req({"x-real-ip": "203.0.113.7", "x-forwarded-for": "198.51.100.1, 203.0.113.7"})
    assert common.client_ip(req) == "203.0.113.7"


def test_client_ip_never_takes_the_client_supplied_first_forwarded_entry():
    req = _Req({"x-forwarded-for": "198.51.100.1, 203.0.113.7"})
    assert common.client_ip(req) == "203.0.113.7"


def test_client_ip_falls_back_to_the_socket():
    assert common.client_ip(_Req({})) == "127.0.0.1"
