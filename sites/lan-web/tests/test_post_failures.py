"""A relay or webhook post that fails is recorded, the way a refused DM is, and
staff see it on the captain-DM page. Every identifier here is synthetic."""
import io
import re
import urllib.error
from dataclasses import replace
from pathlib import Path

import pytest

from app import config, notify
from conftest import sign_in

STAFF = 218890328273321984
CHANNEL = "155592212300824576"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def configured(monkeypatch):
    s = replace(config.settings, discord_relay_url="https://relay.invalid/reply",
                discord_relay_auth="a", discord_webhook_url="https://hook.invalid/x",
                discord_announce_role_id="")
    monkeypatch.setattr(notify, "settings", s)


def refuse(monkeypatch, exc):
    def urlopen(req, timeout=None):
        raise exc
    monkeypatch.setattr(notify.urllib.request, "urlopen", urlopen)


def forbidden():
    return urllib.error.HTTPError("u", 403, "Forbidden", {},
                                  io.BytesIO(b'{"message": "Missing Access", "code": 50001}'))


def failures(fdb):
    return [p for sql, p in fdb.writes if sql.startswith("INSERT INTO lan_post_failures")]


def test_a_refused_relay_post_is_recorded_with_discords_code(fake_db, monkeypatch, configured):
    refuse(monkeypatch, forbidden())
    assert notify.post_relay(CHANNEL, "New team registered: **Red Squad**") is False
    assert failures(fake_db) == [("relay", int(CHANNEL), 50001, "Missing Access",
                                  "New team registered: **Red Squad**")]


def test_an_unreachable_relay_is_recorded_by_the_error_kind(fake_db, monkeypatch, configured):
    refuse(monkeypatch, urllib.error.URLError("down"))
    assert notify.post_relay(CHANNEL, "x" * 300) is False
    [(route, channel, code, detail, excerpt)] = failures(fake_db)
    assert (route, channel, code, detail) == ("relay", int(CHANNEL), None, "URLError")
    assert excerpt == "x" * 120


def test_a_failed_announcement_is_recorded_as_the_webhook(fake_db, monkeypatch, configured):
    refuse(monkeypatch, forbidden())
    assert notify.post_announcement("Doors open at 9") is False
    assert failures(fake_db) == [("webhook", None, 50001, "Missing Access", "Doors open at 9")]


def test_a_post_that_lands_records_nothing(fake_db, monkeypatch, configured):
    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(notify.urllib.request, "urlopen", lambda req, timeout=None: Ok())
    assert notify.post_relay(CHANNEL, "hi") is True
    assert notify.post_announcement("hi") is True
    assert fake_db.writes == []


def test_an_unconfigured_post_is_not_a_failure(fake_db, monkeypatch):
    monkeypatch.setattr(notify, "settings", replace(config.settings, discord_relay_url="",
                                                     discord_webhook_url=""))
    refuse(monkeypatch, AssertionError("nothing may be sent"))
    assert notify.post_relay(CHANNEL, "hi") is False
    assert notify.post_relay("", "hi") is False
    assert notify.post_announcement("hi") is False
    assert fake_db.writes == []


def test_a_record_that_cannot_be_written_still_never_raises(monkeypatch, configured):
    refuse(monkeypatch, forbidden())

    def broken(*a, **k):
        raise RuntimeError("Table 'lan_post_failures' doesn't exist")
    from app import db
    monkeypatch.setattr(db, "execute", broken)
    assert notify.post_relay(CHANNEL, "hi") is False
    assert notify.post_announcement("hi") is False


def test_a_channel_that_is_not_a_snowflake_is_stored_as_none(fake_db, monkeypatch, configured):
    refuse(monkeypatch, forbidden())
    notify.post_relay("general", "hi")
    assert failures(fake_db)[0][1] is None


def test_recent_post_failures_reads_newest_first_and_degrades_to_empty(fake_db, monkeypatch):
    seen = []
    fake_db.add("FROM lan_post_failures", lambda p: seen.append(p) or [{"route": "relay"}])
    assert notify.recent_post_failures() == [{"route": "relay"}] and seen == [(48,)]
    from app import db

    def broken(*a, **k):
        raise RuntimeError("no table")
    monkeypatch.setattr(db, "query_all", broken)
    assert notify.recent_post_failures() == []


# ── the staff page ──────────────────────────────────────────────────────
POSTS = [
    {"route": "relay", "channel_id": int(CHANNEL), "code": 50001, "detail": "Missing Access",
     "excerpt": "New team registered", "failed_at": "2027-07-31 14:00:00"},
    {"route": "webhook", "channel_id": None, "code": None, "detail": "URLError",
     "excerpt": "Doors open", "failed_at": "2027-07-31 13:00:00"}]


@pytest.fixture
def staff_page(monkeypatch):
    """The page with DMs off and every other read empty, as test_captain_reach does."""
    from app import db
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_bot_token=""))
    posts = []

    def query_all(sql, params=None):
        if "FROM lan_admins" in sql:
            return [{"discord_id": STAFF, "label": "staff"}]
        if "FROM lan_post_failures" in sql:
            return list(posts)
        return []
    monkeypatch.setattr(db, "query_all", query_all)
    monkeypatch.setattr(db, "query_one", lambda sql, params=None: None)
    return posts


def test_staff_see_failed_channel_posts_even_with_dms_off(client, staff_page):
    staff_page.extend(POSTS)
    sign_in(client, STAFF)
    html = client.get("/admin/captain-dms").text
    assert "DMs are <strong>off</strong>" in html                   # control: DM checks are off
    assert 'data-post-failed="relay"' in html and f"Relay, channel {CHANNEL}" in html
    assert "New team registered" in html and "Missing Access" in html
    assert 'data-post-failed="webhook"' in html and "Announcement webhook" in html


def test_no_failed_posts_says_so(client, staff_page):
    sign_in(client, STAFF)
    html = client.get("/admin/captain-dms").text
    assert "No channel post has failed." in html and "data-post-failed" not in html


def test_the_failed_post_table_scopes_its_column_headers(client, staff_page):
    staff_page.extend(POSTS)
    sign_in(client, STAFF)
    html = client.get("/admin/captain-dms").text
    head = html[html.index("Channel posts that failed"):]
    head = head[:head.index("</thead>")]
    ths = re.findall(r"<th\s[^>]*>|<th>", head)
    assert len(ths) == 4                                             # control: the header row was found
    assert all('scope="col"' in t for t in ths), ths

def test_the_migration_creates_the_table_and_touches_nothing_else():
    from migrate import split_statements
    path = next((ROOT / "migrations").glob("*_post_failures.sql"))
    [stmt] = [" ".join(s.split()) for s in split_statements(path.read_text(encoding="utf-8"))]
    assert stmt.startswith("CREATE TABLE IF NOT EXISTS lan_post_failures")
    for col in ("route VARCHAR(16) NOT NULL", "channel_id BIGINT UNSIGNED NULL",
                "code INT NULL", "detail VARCHAR(160) NULL", "excerpt VARCHAR(120) NULL"):
        assert col in stmt
