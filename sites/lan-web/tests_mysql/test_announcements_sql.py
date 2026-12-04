"""The announcements list against the table 0031 creates: a post round-trips,
the list is newest first and one edition's, and a removal leaves its log row."""
import pytest

from app import db
from mysql_helpers import EDITION, OTHER_EDITION, STAFF, one, rows, sign_in


@pytest.fixture(autouse=True)
def empty():
    db.execute("DELETE FROM lan_announcements")
    yield
    db.execute("DELETE FROM lan_announcements")


def _seed(edition, title, at):
    return db.execute(
        "INSERT INTO lan_announcements (edition, title, body, posted_at, posted_by) "
        "VALUES (%s,%s,%s,%s,%s)", (edition, title, "text", at, STAFF))


def test_a_post_round_trips_with_its_log_row(client):
    sign_in(client, STAFF)
    r = client.post("/admin/announcements/add", follow_redirects=False,
                    data={"title": "Entry fee set", "body": "Line one\nLine two — \u00a340"})
    assert r.status_code == 303
    row = one("SELECT * FROM lan_announcements")
    assert (row["edition"], row["title"], row["posted_by"]) == (EDITION, "Entry fee set", STAFF)
    assert row["body"] == "Line one\nLine two — \u00a340" and row["edited_at"] is None
    assert one("SELECT COUNT(*) AS c FROM lan_admin_audit WHERE action='announcement_add'")["c"] == 1
    assert "Entry fee set" in client.get("/announcements").text


def test_the_list_is_newest_first_and_this_edition_only(client):
    _seed(EDITION, "Older", "2027-01-05 18:00:00")
    _seed(EDITION, "Newer", "2027-03-01 09:00:00")
    _seed(OTHER_EDITION, "Last year", "2027-04-01 09:00:00")
    page = client.get("/announcements").text
    assert page.index("Newer") < page.index("Older")
    assert "Last year" not in page


def test_an_edit_stamps_it_and_a_removal_keeps_the_text_in_the_log(client):
    pid = _seed(EDITION, "Close date", "2027-01-05 18:00:00")
    sign_in(client, STAFF)
    client.post(f"/admin/announcements/{pid}/edit", data={"title": "Close date", "body": "1 May"},
                follow_redirects=False)
    assert one("SELECT body, edited_at FROM lan_announcements WHERE id=%s", pid)["edited_at"] is not None
    client.post(f"/admin/announcements/{pid}/delete", follow_redirects=False)
    assert rows("SELECT id FROM lan_announcements") == []
    gone = one("SELECT old_value FROM lan_admin_audit WHERE action='announcement_delete'")
    assert "1 May" in gone["old_value"]


def test_another_editions_post_cannot_be_edited_or_removed(client):
    pid = _seed(OTHER_EDITION, "Last year", "2026-07-01 09:00:00")
    sign_in(client, STAFF)
    assert client.post(f"/admin/announcements/{pid}/delete", follow_redirects=False).status_code == 404
    assert client.post(f"/admin/announcements/{pid}/edit", data={"title": "x", "body": "y"},
                       follow_redirects=False).status_code == 404
    assert one("SELECT title FROM lan_announcements WHERE id=%s", pid)["title"] == "Last year"
