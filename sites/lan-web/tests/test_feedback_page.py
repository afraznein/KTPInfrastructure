"""/feedback: the form moved off the home page onto its own page, posting to the same
endpoint with the same two bot guards, and the footer on every shell links it."""
import re
from pathlib import Path

from conftest import sign_in

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_signed_out_gets_the_sign_in_that_comes_back_here(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    html = client.get("/feedback").text
    assert "<h1>Feedback</h1>" in html
    assert 'id="fb-signin" href="http://testserver/login?next=/feedback"' in html
    assert 'id="fb-form"' not in html and "feedback.js" not in html


def test_signed_in_gets_the_form_with_its_guards(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    fake_db.add("FROM lan_players p", None)
    sign_in(client, 7, "someone")
    html = client.get("/feedback").text
    form = re.search(r'<form method="post" action="([^"]+)" id="fb-form">(.*?)</form>', html, re.S)
    assert form.group(1) == "http://testserver/api/feedback"
    body = form.group(2)
    for name in ("website", "started", "category", "body"):
        assert f'name="{name}"' in body, name
    assert sorted(re.findall(r'<option value="(\w+)"', body)) == ["event", "next", "other", "site"]
    assert "Sending as <b>someone</b>" in body
    assert re.search(r'<script src="http://testserver/static/feedback\.js\?v=\w+" defer>', html)


def test_the_script_posts_the_form_and_stamps_how_long_it_was_open():
    js = (STATIC / "feedback.js").read_text(encoding="utf-8")
    assert "fetch(form.action" in js and 'getElementById("fb-started")' in js
    assert "429" in js and "403" in js


def test_the_footer_links_the_feedback_page(client, fake_db):
    fake_db.add("FROM lan_settings", None)
    foot = client.get("/rules").text.split('<footer class="site-foot">', 1)[1]
    assert '<a href="http://testserver/feedback">Feedback</a>' in foot
    assert "#feedback" not in foot
