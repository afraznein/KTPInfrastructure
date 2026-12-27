"""The dated announcements list: public, newest first, stamped on the venue's
clock, and every staff post, edit and removal is one logged transaction."""
import datetime
import re
from dataclasses import replace
from pathlib import Path

import pytest

from app import announcements, config
from conftest import sign_in

STAFF = 218890328273321984
PLAYER = 555000111222333444
APP = Path(__file__).resolve().parents[1] / "app"

ROWS = [
    {"id": 2, "title": "Rule 4.2 changed", "body": "Overtime is now one round.\nSee the rules page.",
     "posted_at": datetime.datetime(2027, 6, 12, 0, 42), "edited_at": datetime.datetime(2027, 6, 12, 1, 5)},
    {"id": 1, "title": "Entry fee set", "body": "<b>$40</b> per player",
     "posted_at": datetime.datetime(2027, 1, 5, 18, 0), "edited_at": None},
]


@pytest.fixture
def site(fake_db, monkeypatch):
    fake_db.posts = list(ROWS)
    fake_db.add("SELECT v FROM lan_settings", None)
    fake_db.add("FROM lan_admins ORDER BY added_at", [{"discord_id": STAFF, "label": "nein"}])
    fake_db.add("FROM lan_players p JOIN lan_teams t ON t.id = p.team_id", None)
    fake_db.add("FROM lan_announcements WHERE edition=%s ORDER BY", lambda p: fake_db.posts)
    fake_db.add("SELECT id, title, body FROM lan_announcements WHERE id=%s AND edition=%s",
                lambda p: next(({"id": r["id"], "title": r["title"], "body": r["body"]}
                                for r in fake_db.posts if r["id"] == p[0]), None))
    fake_db.add("SELECT id FROM lan_announcements WHERE edition=%s AND title=%s AND body=%s",
                lambda p: next(({"id": r["id"]} for r in fake_db.posts
                                if (r["title"], r["body"]) == p[1:3]), None))
    monkeypatch.setattr(config, "settings", replace(config.settings, timezone="America/Denver"))
    return fake_db


def text(resp):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", resp.text))


def audits(fdb):
    return [p for sql, p in fdb.writes if sql.startswith("INSERT INTO lan_admin_audit")]


# ── the public list ──────────────────────────────────────────────────────
def test_news_is_the_announcements_page(client, site):
    r = client.get("/news", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/announcements"
    assert client.get("/news").status_code == 200                # control: the target renders


def test_the_list_is_public_and_dated_on_the_venue_clock(client, site):
    r = client.get("/announcements")
    assert r.status_code == 200
    t = text(r)
    assert "Rule 4.2 changed" in t and "11 Jun 2027, 6:42 PM MDT" in t
    assert "edited 11 Jun 2027, 7:05 PM MDT" in t
    assert "5 Jan 2027, 11:00 AM MST" in t


def test_the_stamp_follows_the_configured_zone(site, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, timezone="America/New_York"))
    assert announcements.local_stamp(datetime.datetime(2027, 6, 12, 0, 42)) == "11 Jun 2027, 8:42 PM EDT"
    assert announcements.local_stamp("2027-06-12 00:42:00") == "11 Jun 2027, 8:42 PM EDT"


def test_the_query_is_this_editions_newest_first(site):
    seen = {}
    site.rules.insert(0, ("FROM lan_announcements WHERE edition=%s ORDER BY",
                          lambda p: seen.setdefault("params", p) and []))
    announcements.recent()
    assert seen["params"][0] == config.edition()
    import inspect
    assert "ORDER BY posted_at DESC, id DESC" in inspect.getsource(announcements.recent)


def test_the_page_keeps_the_order_the_query_gives(client, site):
    t = text(client.get("/announcements"))
    assert t.index("Rule 4.2 changed") < t.index("Entry fee set")


def test_a_post_is_shown_as_text_never_as_markup(client, site):
    page = client.get("/announcements").text
    assert "<b>$40</b>" not in page and "&lt;b&gt;$40&lt;/b&gt;" in page


def test_an_empty_list_says_so(client, site):
    site.posts = []
    assert "Nothing announced yet. The" in client.get("/announcements").text


def test_the_public_get_no_staff_controls(client, site):
    page = client.get("/announcements").text
    assert "/admin/announcements" not in page and "?edit=" not in page
    sign_in(client, PLAYER)
    page = client.get("/announcements?edit=1").text
    assert "/admin/announcements" not in page and "Edit announcement" not in page


def test_the_shared_header_links_the_list():
    assert "('announcements', 'News', 'announcements')" in (APP / "templates" / "_site_header.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("tpl", ["base.html", "reg_base.html"])
def test_both_shells_carry_the_shared_header(tpl):
    assert '{% include "_site_header.html" %}' in (APP / "templates" / tpl).read_text(encoding="utf-8")


def test_the_event_nav_renders_the_link(client, site):
    assert 'href="http://testserver/announcements"' in client.get("/announcements").text


# ── staff: add ───────────────────────────────────────────────────────────
def test_posting_is_one_logged_transaction_stamped_in_utc(client, site):
    sign_in(client, STAFF)
    before = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)
    r = client.post("/admin/announcements/add", follow_redirects=False,
                    data={"title": "  Close   date ", "body": "Registration closes 1 May.\r\n\r\nNo late teams. "})
    assert r.status_code == 303 and r.headers["location"].endswith("/announcements")
    [txn] = site.txns
    assert txn[0].startswith("INSERT INTO lan_announcements") and txn[1].startswith("INSERT INTO lan_admin_audit")
    ed, title, body, at, by = site.writes[0][1]
    assert (ed, title, by) == (config.edition(), "Close date", STAFF)
    assert body == "Registration closes 1 May.\n\nNo late teams."
    assert before <= datetime.datetime.fromisoformat(at) <= before + datetime.timedelta(seconds=30)
    [row] = audits(site)
    assert row[0] == STAFF and row[2] == "announcement_add" and "No late teams." in row[5]


@pytest.mark.parametrize("data,why", [
    ({"title": " ", "body": "x"}, "needs a title"),
    ({"title": "x", "body": " \n "}, "needs some text"),
    ({"title": "x", "body": "y" * 2001}, "under 2000"),
])
def test_a_bad_post_writes_nothing_and_keeps_the_draft(client, site, data, why):
    sign_in(client, STAFF)
    r = client.post("/admin/announcements/add", data=data, follow_redirects=False)
    assert r.status_code == 400 and why in r.text
    assert site.writes == []


def test_a_long_title_is_cut_to_the_column(client, site):
    sign_in(client, STAFF)
    client.post("/admin/announcements/add", data={"title": "t" * 300, "body": "b"}, follow_redirects=False)
    assert len(site.writes[0][1][1]) == 120


# ── staff: edit ──────────────────────────────────────────────────────────
def test_an_edit_records_old_and_new_in_one_transaction(client, site):
    sign_in(client, STAFF)
    r = client.post("/admin/announcements/1/edit", follow_redirects=False,
                    data={"title": "Entry fee set", "body": "$45 per player"})
    assert r.status_code == 303
    [txn] = site.txns
    assert txn[0].startswith("UPDATE lan_announcements SET title=%s, body=%s, edited_at=%s")
    assert site.writes[0][1][3:] == (1, config.edition())
    [row] = audits(site)
    assert row[2] == "announcement_edit" and row[3] == "announcement:1"
    assert "<b>$40</b>" in row[4] and "$45 per player" in row[5]


def test_resaving_the_same_words_is_not_an_edit(client, site):
    sign_in(client, STAFF)
    r = client.post("/admin/announcements/1/edit", follow_redirects=False,
                    data={"title": "Entry fee set", "body": "<b>$40</b> per player"})
    assert r.status_code == 303 and site.writes == []


def test_the_edit_form_is_prefilled_for_staff(client, site):
    sign_in(client, STAFF)
    page = client.get("/announcements?edit=2").text
    assert "Edit announcement" in page and "/admin/announcements/2/edit" in page
    assert 'value="Rule 4.2 changed"' in page


# ── staff: remove ────────────────────────────────────────────────────────
def test_a_removal_keeps_the_text_in_the_staff_log(client, site):
    sign_in(client, STAFF)
    assert client.post("/admin/announcements/2/delete", follow_redirects=False).status_code == 303
    [txn] = site.txns
    assert txn[0].startswith("DELETE FROM lan_announcements WHERE id=%s AND edition=%s")
    [row] = audits(site)
    assert row[2] == "announcement_delete" and "Overtime is now one round." in row[4] and row[5] is None


@pytest.mark.parametrize("path", ["/admin/announcements/99/edit", "/admin/announcements/99/delete"])
def test_a_missing_or_other_editions_post_is_a_404_and_logs_nothing(client, site, path):
    sign_in(client, STAFF)
    r = client.post(path, data={"title": "a", "body": "b"}, follow_redirects=False)
    assert r.status_code == 404 and site.writes == []


# ── who may write ────────────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/admin/announcements/add", "/admin/announcements/1/edit",
                                  "/admin/announcements/1/delete"])
@pytest.mark.parametrize("who", [None, PLAYER])
def test_only_staff_can_change_the_list(client, site, path, who):
    if who:
        sign_in(client, who)
    r = client.post(path, data={"title": "a", "body": "b"}, follow_redirects=False)
    assert r.status_code == 403 and site.writes == []


def test_the_migration_creates_the_table_the_code_reads():
    sql = (APP.parent / "migrations" / "0031_announcements.sql").read_text(encoding="utf-8")
    for col in ("edition", "title", "body", "posted_at", "edited_at", "posted_by"):
        assert re.search(rf"^\s+{col}\s", sql, re.M), col
    assert "VARCHAR(120)" in sql and str(announcements.TITLE_MAX) == "120"


def test_the_same_post_a_second_time_asks_before_it_goes_up_twice(client, site):
    sign_in(client, STAFF)
    again = {"title": ROWS[1]["title"], "body": ROWS[1]["body"]}
    r = client.post("/admin/announcements/add", data=again, follow_redirects=False)
    assert r.status_code == 409 and "is already up. Post it again?" in text(r)
    assert site.writes == []
    r = client.post("/admin/announcements/add", data={**again, "confirmed": "1"}, follow_redirects=False)
    assert r.status_code == 303 and len(audits(site)) == 1
