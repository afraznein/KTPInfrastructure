"""Uploads land on disk in chunks, and the slow calls stay off the event loop."""
import asyncio
import io
import json
import zipfile
from dataclasses import replace

import pytest

from app import uploads
from app.config import settings
from app.routes import demo_routes, extras_routes, public, registration_routes
from conftest import sign_in

DID = 218890328273321984
IDENT = {"player_id": 1, "discord_id": DID, "discord_name": "p", "display_name": "p",
         "steam_id": "STEAM_0:0:1", "is_captain": 1, "team_id": 3,
         "team_name": "T", "team_tag": "T", "seed": 1}
JSON = {"Accept": "application/json"}


def _on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


class _Reader:
    """A file object that records how much any single read asked for."""

    def __init__(self, data):
        self.buf = io.BytesIO(data)
        self.asks = []

    def read(self, n=-1):
        self.asks.append(n)
        return self.buf.read(n)


def test_spool_reads_in_bounded_chunks(tmp_path):
    src = _Reader(b"x" * (uploads.CHUNK * 3 + 5))
    path, size = uploads.spool(src, tmp_path, uploads.CHUNK * 4)
    assert size == uploads.CHUNK * 3 + 5
    assert path.read_bytes() == b"x" * size
    assert all(0 < n <= uploads.CHUNK for n in src.asks)


def test_spool_past_the_limit_raises_and_leaves_nothing(tmp_path):
    with pytest.raises(uploads.TooLarge):
        uploads.spool(io.BytesIO(b"x" * 101), tmp_path, 100)
    assert list(tmp_path.iterdir()) == []


def test_spool_at_the_limit_is_kept(tmp_path):
    path, size = uploads.spool(io.BytesIO(b"x" * 100), tmp_path, 100)
    assert size == 100 and path.exists()


def test_zip_into_drops_the_spool(tmp_path):
    tmp = tmp_path / "a.part"
    tmp.write_bytes(b"demo")
    uploads.zip_into(tmp, tmp_path / "1.zip", "m.dem")
    assert not tmp.exists()
    assert zipfile.ZipFile(tmp_path / "1.zip").read("m.dem") == b"demo"


@pytest.fixture
def demo_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(demo_routes, "settings", replace(settings, demo_dir=str(tmp_path),
                                                         demo_max_bytes=1000))
    return tmp_path


def test_an_oversize_demo_is_413_with_no_row_and_no_file(client, fake_db, demo_dir):
    fake_db.add("FROM lan_players p", IDENT)
    sign_in(client, DID)
    r = client.post("/demos/upload", files={"file": ("m.dem", b"x" * 1001)}, headers=JSON)
    assert r.status_code == 413
    assert fake_db.writes == []
    assert list(demo_dir.iterdir()) == []


def test_a_zip_is_stored_as_sent_and_no_spool_is_left(client, fake_db, demo_dir):
    fake_db.add("FROM lan_players p", IDENT)
    sign_in(client, DID)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("m.dem", uploads.DEMO_MAGIC + b"demo")
    r = client.post("/demos/upload", files={"file": ("m.zip", buf.getvalue())}, headers=JSON)
    assert r.status_code == 200
    assert [p.name for p in demo_dir.iterdir()] == ["000001.zip"]
    assert (demo_dir / "000001.zip").read_bytes() == buf.getvalue()


def test_a_refused_photo_leaves_no_spool(client, fake_db, tmp_path, monkeypatch):
    monkeypatch.setattr(extras_routes, "settings", replace(settings, photo_dir=str(tmp_path)))
    fake_db.add("FROM lan_players p", IDENT)
    fake_db.add("FROM lan_photos WHERE uploaded_by", {"total": 0, "last_hour": 0})
    sign_in(client, DID)
    pytest.importorskip("PIL.Image")
    r = client.post("/gallery/upload", files={"file": ("a.png", b"not an image")}, headers=JSON)
    assert r.status_code == 400
    assert list(tmp_path.iterdir()) == []


def test_the_blocking_steps_run_in_the_thread_pool(client, fake_db, demo_dir, monkeypatch):
    seen = []
    real = uploads.zip_into

    def spy(*a):
        seen.append(_on_event_loop())
        return real(*a)

    monkeypatch.setattr(uploads, "zip_into", spy)
    fake_db.add("FROM lan_players p", IDENT)
    sign_in(client, DID)
    client.post("/demos/upload", files={"file": ("m.dem", uploads.DEMO_MAGIC + b"demo")},
                headers=JSON)
    assert seen == [False]


# ── /watch/servers.json ──────────────────────────────────────────────────
@pytest.fixture
def hud(monkeypatch):
    calls = []

    class _R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(url, timeout):
        calls.append(timeout)
        return _R(json.dumps({"servers": [{"hostname": "KTP LAN 1", "online": True,
                                           "players": 7}]}).encode())

    monkeypatch.setattr(public.urllib.request, "urlopen", fake_open)
    monkeypatch.setitem(public._hud_cache, "until", 0.0)
    return calls


def test_the_watch_status_is_cached_between_visitors(client, hud):
    for _ in range(5):
        body = client.get("/watch/servers.json").json()
    assert body["servers"][0]["players"] == 7
    assert len(hud) == 1


def test_the_watch_status_call_times_out_in_a_second(client, hud):
    client.get("/watch/servers.json")
    assert hud == [1.0]


def test_a_dead_backend_is_cached_too(client, monkeypatch):
    calls = []

    def boom(url, timeout):
        calls.append(1)
        raise OSError("down")

    monkeypatch.setattr(public.urllib.request, "urlopen", boom)
    monkeypatch.setitem(public._hud_cache, "until", 0.0)
    for _ in range(3):
        assert client.get("/watch/servers.json").json()["ok"] is False
    assert len(calls) == 1


# ── league history from async captain routes ─────────────────────────────
def test_the_captain_failure_page_renders_off_the_event_loop(monkeypatch):
    seen = []

    def page(*a, **kw):
        seen.append(_on_event_loop())
        return "page"

    monkeypatch.setattr(registration_routes, "_captain_page", page)
    assert asyncio.run(registration_routes._captain_page_off_loop(None, 1)) == "page"
    assert seen == [False]
