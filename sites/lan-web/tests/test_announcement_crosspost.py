"""A news post can go to the Discord announcements channel as it is posted,
through the same webhook as the site banner. Ids here are made up."""
from dataclasses import replace

import pytest

from app import config, notify
from app.routes import announcement_routes
from conftest import sign_in
from test_announcements import STAFF, site  # noqa: F401  (fixture)

HOOK = "https://discord.invalid/hook"


@pytest.fixture
def posts(client, site, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_webhook_url=HOOK))
    sent = []
    monkeypatch.setattr(notify, "post_announcement", lambda text: sent.append(text) or True)
    sign_in(client, STAFF)
    return sent


def add(client, **data):
    return client.post("/admin/announcements/add", data=data, follow_redirects=False)


def test_a_ticked_post_goes_to_discord_with_its_title_text_and_link(client, posts):
    r = add(client, title="Fee set", body="Forty a head.", crosspost="1")
    assert r.status_code == 303 and r.headers["location"].endswith("/announcements?dw=ok")
    [text] = posts
    assert text.startswith("**Fee set**\n") and "Forty a head." in text
    assert text.rstrip().endswith("/announcements?src=discord")


def test_an_unticked_post_stays_on_the_site(client, posts):
    r = add(client, title="Fee set", body="Forty a head.")
    assert r.status_code == 303 and r.headers["location"].endswith("/announcements")
    assert posts == []


def test_a_failed_post_says_so_and_the_news_is_still_saved(client, posts, site, monkeypatch):
    monkeypatch.setattr(notify, "post_announcement", lambda text: False)
    r = add(client, title="Fee set", body="Forty a head.", crosspost="1")
    assert r.headers["location"].endswith("?dw=fail")
    assert site.writes[0][0].startswith("INSERT INTO lan_announcements")
    assert "Discord post failed" in " ".join(client.get(r.headers["location"]).text.split()).replace(
        "<strong>", "").replace("</strong>", "")


def test_with_the_webhook_unset_nothing_is_posted_and_the_tick_is_off(client, posts, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_webhook_url=""))
    assert add(client, title="Fee set", body="x", crosspost="1").headers["location"].endswith("/announcements")
    assert posts == []
    page = client.get("/announcements").text
    assert 'name="crosspost" value="1" disabled' in page and "webhook is not set" in page


def test_the_form_offers_the_tick_ticked_when_the_webhook_is_set(client, posts):
    assert 'name="crosspost" value="1" checked' in client.get("/announcements").text


def test_an_edit_never_reposts(client, posts):
    assert 'name="crosspost"' not in client.get("/announcements?edit=1").text
    client.post("/admin/announcements/1/edit", data={"title": "New", "body": "x", "crosspost": "1"},
                follow_redirects=False)
    assert posts == []


def test_typed_markup_is_shown_as_typed_and_a_long_post_fits_one_message():
    text = announcement_routes.discord_text("[x](http://e)", "*" * 2000, "https://site/announcements")
    assert text.startswith(r"**\[x\]\(http\://e\)**" + "\n")
    assert len(text) <= 1900 and text.endswith("\u2026\nhttps://site/announcements")
    assert "\\*" in text and not text.endswith("\\")
