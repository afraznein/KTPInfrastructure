"""Names reach confirm() prompts and scripts as data, never as code.

Team names are registered publicly and shown on staff pages. Interpolated into
an inline handler like onsubmit="return confirm('Delete {{ t.name }}')", HTML
escaping does not help: the browser decodes &#39; back to ' before the handler
runs. These render the pages with hostile names and check that no event
handler or script carries them, and that data-confirm holds them as text."""
import json
import re
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app import audit, auth, awards, config, db
from app import schedule as sched
from app.routes import admin_routes
from conftest import sign_in

STAFF = 100000000000000301
OTHER = 100000000000000302

HOSTILE = [
    "x');alert(1);//",
    "O'Brien <img src=x onerror=alert(1)>",
    'q"><script>alert(1)</script>',
]

TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates"
STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


class Page(HTMLParser):
    """Attribute values come back entity-decoded, the way the browser sees them."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.handlers, self.confirms, self.scripts, self.hrefs, self.tags = [], [], [], [], []
        self._in_script = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for k, v in attrs:
            if k.startswith("on"):
                self.handlers.append(v or "")
            elif k == "data-confirm":
                self.confirms.append(v)
            elif k == "href":
                self.hrefs.append(v or "")
        self._in_script = tag == "script"

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False

    def handle_data(self, data):
        if self._in_script:
            self.scripts.append(data)


def _no_code_carries(page):
    assert not any("alert(" in h for h in page.handlers), page.handlers
    assert not any("alert(" in s for s in page.scripts)
    assert "img" not in page.tags                           # the name never became markup


class Fake:
    """Answers by SQL substring; anything unmatched reads as empty."""

    def __init__(self):
        self.all, self.one = [], []

    def query_all(self, sql, params=None):
        flat = " ".join(sql.split())
        return next((v for n, v in self.all if n in flat), [])

    def query_one(self, sql, params=None):
        flat = " ".join(sql.split())
        return next((v for n, v in self.one if n in flat), None)

    def execute(self, sql, params=None):
        raise AssertionError("a page render must not write")

    def execute_all(self, statements):
        raise AssertionError("a page render must not write")


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(f, fn))
    return f


def _as_staff(client, fake, admins=None):
    fake.all.append(("FROM lan_admins", admins or [{"discord_id": STAFF, "label": "staff"}]))
    sign_in(client, STAFF)


@pytest.mark.parametrize("name", HOSTILE)
def test_admin_team_delete_prompt_carries_the_name_as_data(client, fake, name):
    fake.all.append(("FROM lan_teams WHERE edition", [
        {"id": 5, "name": name, "tag": None, "seed": None, "registered_by": None, "approved_at": None}]))
    _as_staff(client, fake)
    r = client.get("/admin/rosters")
    assert r.status_code == 200
    page = Page(r.text)
    _no_code_carries(page)
    assert f"Delete {name} and its roster?" in page.confirms


@pytest.fixture
def master(monkeypatch):
    """Only a master is shown the Revoke buttons."""
    monkeypatch.setattr(auth, "settings",
                        replace(config.settings, master_admin_discord_ids=frozenset({STAFF})))


@pytest.mark.parametrize("name", HOSTILE)
def test_admin_staff_revoke_prompt_carries_the_label_as_data(client, fake, master, name):
    _as_staff(client, fake, [{"discord_id": STAFF, "label": "staff"},
                             {"discord_id": OTHER, "label": name}])
    r = client.get("/admin/staff-access")
    assert r.status_code == 200
    page = Page(r.text)
    _no_code_carries(page)
    assert f"Revoke staff access for {name}?" in page.confirms


def test_master_revoke_prompt_keeps_its_line_breaks(client, fake, master, monkeypatch):
    monkeypatch.setattr(admin_routes, "settings",
                        replace(config.settings, master_admin_discord_ids=frozenset({OTHER})))
    _as_staff(client, fake, [{"discord_id": STAFF, "label": "staff"},
                             {"discord_id": OTHER, "label": "Able"}])
    page = Page(client.get("/admin/staff-access").text)
    assert ("Revoke staff access for Able?\n\nThey are a MASTER — this also takes away "
            "the authority to publish an award.") in page.confirms


def test_the_raw_attribute_is_html_escaped(client, fake):
    fake.all.append(("FROM lan_teams WHERE edition", [
        {"id": 5, "name": HOSTILE[1], "tag": None, "seed": None, "registered_by": None,
         "approved_at": None}]))
    _as_staff(client, fake)
    text = client.get("/admin/rosters").text
    assert 'data-confirm="Delete O&#39;Brien &lt;img src=x onerror=alert(1)&gt; and its roster?"' in text


@pytest.mark.parametrize("name", HOSTILE)
def test_audit_undo_prompt_carries_team_names_as_data(client, fake, monkeypatch, name):
    monkeypatch.setattr(audit, "recent", lambda limit=200: [
        {"id": 1, "scope": "schedule", "ref": "11", "actor": None, "prev_a": None, "prev_b": None,
         "new_a": 2, "new_b": 1, "prev_winner": None, "new_winner": None, "at": None,
         "action": "score"}])
    monkeypatch.setattr(sched, "get_matches", lambda *a, **k: [
        {"id": 11, "round": 1, "a_name": name, "b_name": "Bravo", "team_a_id": 1, "team_b_id": 2}])
    _as_staff(client, fake)
    r = client.get("/admin/audit")
    assert r.status_code == 200
    page = Page(r.text)
    _no_code_carries(page)
    # an unset score renders as markup on the page and as plain text in the prompt
    assert f"Restore R1: {name} v Bravo to none?" in page.confirms


@pytest.mark.parametrize("name", HOSTILE)
def test_award_delete_prompt_carries_the_title_as_data(client, fake, monkeypatch, name):
    monkeypatch.setattr(awards, "all_awards", lambda *a: [
        {"id": 3, "slug": "mvp", "title": name, "kind": "player", "is_open": 1}])
    monkeypatch.setattr(awards, "targets", lambda kind: [])
    monkeypatch.setattr(awards, "total_votes", lambda award_id: 0)
    monkeypatch.setattr(awards, "results", lambda a: [])
    _as_staff(client, fake)
    r = client.get("/awards")
    assert r.status_code == 200
    page = Page(r.text)
    _no_code_carries(page)
    assert f"Delete {name} and its votes?" in page.confirms


@pytest.mark.parametrize("name", HOSTILE)
def test_station_and_stream_delete_prompts_carry_labels_as_data(client, fake, name):
    fake.all.append(("FROM lan_stations", [
        {"id": 1, "label": name, "connect": "10.0.0.1:27015", "password": None, "now_playing": None,
         "status": "idle", "sort_order": 0}]))
    fake.all.append(("FROM lan_streams", [
        {"id": 2, "label": name, "url": "https://twitch.tv/x", "caster": None, "live": 0,
         "sort_order": 0}]))
    _as_staff(client, fake)
    r = client.get("/stations")
    assert r.status_code == 200
    page = Page(r.text)
    _no_code_carries(page)
    assert page.confirms.count(f"Delete {name}?") == 2


@pytest.fixture
def drawn(monkeypatch):
    """/stations and /watch are held for the public until the draw; these read them after it."""
    from app import event_field
    monkeypatch.setattr(event_field, "schedule_drawn", lambda: True)


def test_a_stream_url_that_is_not_http_is_not_linked(client, fake, drawn):
    fake.all.append(("FROM lan_streams", [
        {"id": 2, "label": "Bad", "url": "javascript:alert(1)", "caster": None, "live": 1,
         "sort_order": 0},
        {"id": 3, "label": "Good", "url": "https://twitch.tv/good", "caster": None, "live": 1,
         "sort_order": 1}]))
    page = Page(client.get("/stations").text)
    assert not any(h.lower().startswith("javascript:") for h in page.hrefs)
    assert "https://twitch.tv/good" in page.hrefs            # control: real links survive


@pytest.mark.parametrize("name", HOSTILE)
def test_twitch_channel_is_a_json_string_in_the_script(client, fake, drawn, name):
    fake.one.append(("FROM lan_settings", {"v": name}))
    r = client.get("/watch")
    assert r.status_code == 200
    page = Page(r.text)
    embed = next(s for s in page.scripts if "Twitch.Embed" in s)
    assert "</script>" not in embed and "<script>" not in embed
    m = re.search(r'channel: ("(?:[^"\\]|\\.)*"),', embed)
    assert m, embed                                          # the value is one JSON string literal
    assert json.loads(m.group(1)) == name


def test_the_confirm_script_is_served_and_loaded(client, fake):
    assert "data-confirm" in (STATIC / "confirm.js").read_text(encoding="utf-8")
    page = client.get("/watch").text
    assert "/static/confirm.js" in page
    assert client.get("/static/confirm.js").status_code == 200


# ── every template, not just the pages rendered above ────────────────────────
_HANDLER = re.compile(r"""\son[a-z]+\s*=\s*("[^"]*"|'[^']*')""", re.S)
_SCRIPT = re.compile(r"<script[^>]*>(.*?)</script>", re.S)
_EXPR = re.compile(r"\{\{(.*?)\}\}", re.S)


def _template_findings(src):
    out = []
    for m in _HANDLER.finditer(src):
        if "{{" in m.group(1) or "{%" in m.group(1):
            out.append(("handler", m.group(0).strip()[:80]))
    for m in _SCRIPT.finditer(src):
        for e in _EXPR.finditer(m.group(1)):
            if not re.search(r"\|\s*tojson\s*$", e.group(1).strip()):
                out.append(("script", e.group(0)))
    if re.search(r"""href\s*=\s*["']\s*javascript:""", src, re.I):
        out.append(("javascript-url", ""))
    return out


def test_the_sweep_finds_what_it_is_looking_for():
    # control: each shape this guards against is detected
    assert _template_findings("""<form onsubmit="return confirm('{{ t.name }}')">""")
    assert _template_findings("<script>var n = \"{{ t.name }}\";</script>")
    assert _template_findings("""<a href="javascript:go()">""")
    assert not _template_findings("<script>var n = {{ t.name|tojson }};</script>")
    assert not _template_findings("""<form data-confirm="Delete {{ t.name }}?">""")


def test_no_template_interpolates_into_a_handler_or_script():
    files = sorted(TEMPLATES.glob("*.html"))
    assert len(files) > 20                                   # control: the probe sees the templates
    hits = {p.name: f for p in files if (f := _template_findings(p.read_text(encoding="utf-8")))}
    assert hits == {}
