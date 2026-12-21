"""Inputs and outbound messages the second code pass found unguarded: the draft
pool's edition, ballots, failed uploads, staff text widths, scores, links and
markdown in Discord messages, refused DMs, removal-request volume, the identity
history filter, and which database errors are reported as a taken value."""
import io
import os
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import admin_audit, awards, common, config, db, identity, notify, uploads
from app.routes import api_routes, checkin_routes
from conftest import sign_in

STAFF = 218890328273321984


# ── LW-B20: the draft pool is this edition's ──────────────────────────────
def test_the_draft_pool_reads_only_the_running_edition(fake_db):
    seen = []
    fake_db.add("FROM lan_players WHERE checked_in_at IS NOT NULL",
                lambda p: seen.append(p) or [])
    checkin_routes._draft_pool()
    assert seen == [(config.edition(), config.edition())]   # the players and their teams


# ── LW-B24: a ballot names someone on it ─────────────────────────────────
def test_a_vote_for_someone_not_on_the_ballot_is_refused(fake_db):
    fake_db.add("SELECT is_open, kind FROM lan_awards WHERE id", {"is_open": 1, "kind": "team"})
    fake_db.add("SELECT id, name AS label FROM lan_teams", [{"id": 4, "label": "Alpha"}])
    with pytest.raises(ValueError, match="isn't on this award's ballot"):
        awards.cast_vote(1, STAFF, 999)
    assert fake_db.writes == []
    awards.cast_vote(1, STAFF, 4)
    assert fake_db.writes[-1][1] == (1, STAFF, 4)


# ── LW-B27: a failed upload leaves no row and no file ────────────────────
def test_a_failed_zip_removes_the_partial_archive(tmp_path, monkeypatch):
    src = tmp_path / "x.part"
    src.write_bytes(b"HLDEMO" + b"0" * 100)
    final = tmp_path / "000001.zip"

    def boom(self, *a, **k):
        raise OSError("disk full")
    monkeypatch.setattr("zipfile.ZipFile.write", boom)
    with pytest.raises(OSError):
        uploads.zip_into(src, final, "m.dem")
    assert not final.exists() and not src.exists()


def test_startup_sweeps_only_stale_spool_files(tmp_path):
    old, new, kept = tmp_path / "a.part", tmp_path / "b.part", tmp_path / "000001.zip"
    for p in (old, new, kept):
        p.write_bytes(b"x")
    past = time.time() - 7200
    os.utime(old, (past, past))
    assert uploads.sweep_parts(tmp_path) == 1
    assert not old.exists() and new.exists() and kept.exists()


def test_the_public_lists_skip_an_upload_that_never_landed(fake_db, client, monkeypatch):
    from app import demos
    seen = []
    fake_db.add("FROM lan_photos ph", lambda p: seen.append("photos") or [])
    fake_db.add("FROM lan_demos d", lambda p: seen.append("demos") or [])
    monkeypatch.setattr(demos, "label_maps", lambda *a: ({}, {}))
    assert client.get("/api/photos").json() == []
    assert demos.listing() == []
    assert seen == ["photos", "demos"]
    sqls = [" ".join(q.split()) for q in fake_db.queries] if hasattr(fake_db, "queries") else []
    import inspect
    assert "ph.stored_name <> 'pending'" in inspect.getsource(api_routes.api_photos)
    assert '"WHERE d.edition=%s AND d.stored_name IS NOT NULL"' in inspect.getsource(demos.listing)


def test_a_photo_that_could_not_be_placed_loses_its_row(client, fake_db, tmp_path, monkeypatch):
    from app.routes import extras_routes
    monkeypatch.setattr(extras_routes, "settings", replace(extras_routes.settings, photo_dir=str(tmp_path)))
    monkeypatch.setattr(extras_routes, "_may_post_photos", lambda r: True)
    monkeypatch.setattr(extras_routes.auth, "is_admin", lambda r: True)
    monkeypatch.setattr(extras_routes.photos, "image_check", lambda p: True)
    monkeypatch.setattr(extras_routes.photos, "strip_metadata", lambda p: False)
    monkeypatch.setattr(extras_routes.photos, "detected_ext", lambda p: "png")

    def full(tmp, final):
        raise OSError("disk full")
    monkeypatch.setattr(extras_routes.uploads, "place", full)
    fake_db.add("FROM lan_admins", [{"discord_id": STAFF, "label": "s"}])
    sign_in(client, STAFF)
    with pytest.raises(OSError):
        client.post("/gallery/upload", files={"file": ("s.png", b"\x89PNG....")})
    assert [s for s, _ in fake_db.writes] == [
        fake_db.writes[0][0], "DELETE FROM lan_photos WHERE id=%s"]
    assert fake_db.writes[0][0].startswith("INSERT INTO lan_photos")
    assert list(tmp_path.glob("*.part")) == []


# ── LW-B28: staff text is cut to the column; scores are bounded ──────────
def test_an_over_long_staff_team_name_is_cut_not_a_500(client, fake_db):
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "s"}])
    fake_db.add("FROM lan_settings", None)
    sign_in(client, STAFF)
    r = client.post("/admin/team/add", data={"name": "N" * 200, "tag": "T" * 40},
                    follow_redirects=False)
    assert r.status_code == 303
    _, params = fake_db.writes[0]
    assert len(params[1]) == 64 and len(params[2]) == 16


@pytest.mark.parametrize("score", ["99999999999999999999", "10000"])
def test_a_score_past_the_column_is_a_400_not_a_500(client, fake_db, score):
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "s"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    from test_any_field_pages import _field
    _field(fake_db, 10)  # the refusal re-renders the schedule page
    sign_in(client, STAFF)
    r = client.post("/schedule/report", data={"match_id": "1", "score_a": score, "score_b": "1"},
                    follow_redirects=False)
    assert r.status_code == 400 and fake_db.writes == []


# ── LW-B29: outbound links ignore the Host header once a base URL is set ──
class _URL:
    def __init__(self, host):
        self.host, self.path = host, "/admin/registration"

    def __str__(self):
        return f"https://{self.host}{self.path}"


def _req(host="evil.test"):
    return SimpleNamespace(url_for=lambda name, **params: _URL(host))


def test_a_configured_base_url_builds_the_link(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, base_url="https://lan.example/"))
    assert common.outbound_url(_req(), "admin_registration") == "https://lan.example/admin/registration"


@pytest.mark.parametrize("base", ["http://127.0.0.1:8099", "http://localhost:8099", ""])
def test_a_loopback_or_empty_base_url_falls_back_to_the_request(monkeypatch, base):
    monkeypatch.setattr(config, "settings", replace(config.settings, base_url=base))
    assert common.outbound_url(_req("site.test"), "x") == "https://site.test/admin/registration"


# ── LW-B30: typed text cannot become markdown in the bot's message ───────
def test_markdown_in_typed_text_is_escaped():
    out = notify.md("[Approve here](https://example.test) **x** <#1> `y` # z")
    assert "[" not in out.replace("\\[", "") and "](" not in out
    assert out.count("\\*") == 4 and "\\<\\#1\\>" in out and "\\`y\\`" in out


def test_the_removal_alert_escapes_caption_reason_and_name(monkeypatch):
    monkeypatch.setattr(common, "outbound_url", lambda r, n, **p: "https://x/" + n)
    msg = api_routes._removal_message(None, {"id": 3, "caption": "[c](https://e.test)"},
                                      {"discord_name": "**n**", "discord_id": 1}, "_r_")
    assert "\\[c\\]\\(https\\://e.test\\)" in msg and "\\*\\*n\\*\\*" in msg and "\\_r\\_" in msg


# ── LW-B31: a refused DM is recorded and listed ──────────────────────────
def test_a_refused_dm_is_recorded_with_discords_code(fake_db, monkeypatch):
    import urllib.error
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_bot_token="t"))
    monkeypatch.setattr(notify, "settings", config.settings)

    def refused(discord_id, content, token):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {},
                                     io.BytesIO(b'{"message": "Cannot send messages to this user", "code": 50007}'))
    monkeypatch.setattr(notify, "_dm", refused)
    assert notify.notify_user(155592212300824576, "you're up") is False
    (sql, params), = fake_db.writes
    assert sql.startswith("INSERT INTO lan_dm_failures")
    assert params == (155592212300824576, 50007, "Cannot send messages to this user")


def test_a_dm_that_lands_records_nothing(fake_db, monkeypatch):
    monkeypatch.setattr(notify, "settings", replace(config.settings, discord_bot_token="t"))
    monkeypatch.setattr(notify, "_dm", lambda *a: None)
    assert notify.notify_user(1, "x") is True and fake_db.writes == []


# ── LW-B35: removal requests are capped per account per hour ─────────────
def test_removal_requests_stop_at_the_hourly_cap(client, fake_db, monkeypatch):
    monkeypatch.setattr(api_routes.notify, "post_relay", lambda *a: True)
    fake_db.add("FROM lan_photos WHERE id", {"id": 5, "caption": None})
    fake_db.add("COUNT(*) AS n FROM lan_photo_removal_requests",
                {"n": api_routes.REMOVALS_PER_HOUR})
    fake_db.add("FROM lan_photo_removal_requests", None)
    sign_in(client, STAFF, "n")
    r = client.post("/api/photos/5/removal-request", json={"reason": "x"})
    assert r.status_code == 429 and fake_db.writes == []


# ── LW-C07: a player's history is that player's ───────────────────────────
def test_the_history_filter_can_match_a_target_exactly(fake_db):
    seen = []
    fake_db.add("FROM lan_admin_audit", lambda p: seen.append(p) or [])
    admin_audit.recent(limit=200, target="player:12", exact=True)
    admin_audit.recent(limit=200, target="player:12")
    assert seen[0][0] == "player:12" and seen[1][0] == "player:12%"


# ── LW-C08: an outage is not reported as a taken value ───────────────────
REQ = SimpleNamespace(session={"discord_id": STAFF, "discord_name": "s"})


def test_a_database_outage_is_not_called_a_race(monkeypatch):
    import pymysql

    def down(stmts):
        raise pymysql.err.OperationalError(2003, "Can't connect")
    monkeypatch.setattr(db, "execute_all", down)
    with pytest.raises(pymysql.err.OperationalError):
        identity._guarded(REQ, "player_discord", 1, "discord_id", None, 5, None, "5")


def test_a_taken_value_is_still_refused_in_words(monkeypatch):
    import pymysql

    def taken(stmts):
        raise pymysql.err.IntegrityError(1062, "Duplicate entry for key 'uq_discord'")
    monkeypatch.setattr(db, "execute_all", taken)
    with pytest.raises(identity.Refused, match="another player took that value"):
        identity._guarded(REQ, "player_discord", 1, "discord_id", None, 5, None, "5")
