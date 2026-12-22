"""Master staff edit the rules on the site: every edit is a staff-log row in the
same transaction, any staff can read the change log, a stale form is refused,
and every #rules-N / #conduct-N anchor keeps landing."""
import re
import sqlite3

import pytest

from app import config, db, rules_text
from conftest import sign_in
from test_edition_isolation import _pages
from test_rules_contents import CITED

MASTER = 218890328273321984          # in the default master list
STAFF = 700000000000000001           # staff, not master
ED = config.settings.edition

SCHEMA = """
CREATE TABLE lan_rules (edition TEXT PRIMARY KEY, doc TEXT, version INTEGER NOT NULL DEFAULT 0,
  updated_by INTEGER, updated_at TEXT);
CREATE TABLE lan_admin_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, actor INTEGER NOT NULL,
  actor_name TEXT, action TEXT NOT NULL, target TEXT, old_value TEXT, new_value TEXT,
  at TEXT DEFAULT CURRENT_TIMESTAMP);
"""
OWN = ("lan_rules", "lan_admin_audit")


class RulesDB:
    """lan_rules and lan_admin_audit in SQLite; every other query goes to the
    shared fake, so the pages around the editor render as they do elsewhere."""

    def __init__(self, fake):
        self.fake = fake
        self.conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.txns = 0

    @staticmethod
    def _ours(sql):
        return any(t in sql for t in OWN)

    def _run(self, sql, params):
        sql = sql.replace("%s", "?").replace("INSERT IGNORE", "INSERT OR IGNORE")
        return self.conn.execute(sql, tuple(params or ()))

    def query_one(self, sql, params=None):
        if not self._ours(sql):
            return self.fake.query_one(sql, params)
        row = self._run(sql, params).fetchone()
        return dict(row) if row else None

    def query_all(self, sql, params=None):
        if not self._ours(sql):
            return self.fake.query_all(sql, params)
        return [dict(r) for r in self._run(sql, params).fetchall()]

    def execute(self, sql, params=None):
        if not self._ours(sql):
            return self.fake.execute(sql, params)
        return self._run(sql, params).lastrowid

    def execute_all(self, statements):
        self.txns += 1
        self.conn.execute("BEGIN")
        try:
            for sql, params in statements:
                assert self._ours(sql), sql
                self._run(sql, params)
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def audits(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM lan_admin_audit ORDER BY id")]

    def stored(self):
        r = self.conn.execute("SELECT * FROM lan_rules WHERE edition=?", (ED,)).fetchone()
        return dict(r) if r else None


@pytest.fixture
def rdb(fake_db, monkeypatch):
    _pages(fake_db, 10)
    fake_db.add("FROM lan_admins", [{"discord_id": STAFF, "label": "desk"},
                                    {"discord_id": MASTER, "label": "nein"}])
    r = RulesDB(fake_db)
    for fn in ("query_one", "query_all", "execute", "execute_all"):
        monkeypatch.setattr(db, fn, getattr(r, fn))
    return r


def _form(anchor, **over):
    doc, version = rules_text.load(ED)
    sec = rules_text.section(doc, anchor)
    f = {"anchor": anchor, "version": str(version), "title": sec["title"]}
    for i, r in enumerate(sec["rules"]):
        f[f"no_{i}"], f[f"body_{i}"] = r["no"], r["body"]
    f.update(over)
    return f


def _save(client, form):
    return client.post("/admin/rules/section", data=form, follow_redirects=False)


def _rules_page(client):
    r = client.get("/rules")
    assert r.status_code == 200 and "Code of Conduct" in r.text
    return r.text


# ── the shipped text ──────────────────────────────────────────────────────
def test_the_shipped_text_survives_the_sanitizer_unchanged():
    doc = rules_text.default_doc()
    bodies = [r["body"] for p in doc["parts"] for s in p["sections"] for r in s["rules"]]
    assert len(bodies) > 40                                   # control: the default loaded
    assert [b for b in bodies if rules_text.clean(b) != b] == []


def test_the_shipped_rules_name_no_client_version(client, rdb):
    numbered = re.compile(r"\bv?\d+\.\d+\.\d+\b")
    assert numbered.search("client (v1.2.3) running")         # control: the pattern finds one
    assert numbered.findall(rules_text.DEFAULT_PATH.read_text(encoding="utf-8")) == []
    page = _rules_page(client)
    assert "KTP AntiCheat client (the current version) running" in page


def test_the_shipped_anchors_are_the_cited_ones():
    assert rules_text.anchors(rules_text.default_doc()) == CITED


def test_the_sanitizer_keeps_rule_markup_and_drops_the_rest():
    dirty = ('<strong>ok</strong> <script>alert(1)</script><em onclick="x()">e</em> '
             '<a href="javascript:alert(1)">bad</a> <a href="https://ktpleague.gg/client">good</a>'
             '<img src=x onerror=alert(1)><code>.tech</code><ul><li>one')
    out = rules_text.clean(dirty)
    assert "<strong>ok</strong>" in out and "<em>e</em>" in out and "<code>.tech</code>" in out
    assert '<a href="https://ktpleague.gg/client">good</a>' in out
    assert "<script" not in out and "onclick" not in out and "javascript:" not in out and "<img" not in out
    assert out.endswith("<ul><li>one</li></ul>")              # unclosed tags are closed
    assert "alert(1)" in out                                  # the script's text is kept, as text


# ── who may do what ───────────────────────────────────────────────────────
def test_staff_read_the_editor_without_forms_and_cannot_save(client, rdb):
    sign_in(client, STAFF)
    page = client.get("/admin/rules")
    assert page.status_code == 200 and "Change log" in page.text
    assert "/admin/rules/section" not in page.text
    r = _save(client, _form("rules-3", body_0="changed"))
    assert r.status_code == 403
    assert rdb.audits() == [] and rdb.stored() is None


def test_a_master_sees_one_form_per_section(client, rdb):
    sign_in(client, MASTER)
    page = client.get("/admin/rules").text
    assert page.count('action="http://testserver/admin/rules/section"') == len(CITED)


def test_the_rules_page_links_staff_to_the_editor(client, rdb):
    sign_in(client, STAFF)
    assert "Rules change log" in _rules_page(client)
    sign_in(client, MASTER)
    assert "Edit the rules" in _rules_page(client)
    client.cookies.clear()
    assert "/admin/rules" not in _rules_page(client)


# ── an edit ───────────────────────────────────────────────────────────────
def test_an_edit_shows_on_the_rules_page_and_is_logged(client, rdb):
    sign_in(client, MASTER, "nein")
    before = rules_text.section(rules_text.default_doc(), "rules-3")["rules"][2]
    assert before["no"] == "3.3" and "(the current version)" in before["body"]
    new_body = before["body"].replace("the current version", "v9.9.9 or newer")
    r = _save(client, _form("rules-3", body_2=new_body))
    assert r.status_code == 303 and r.headers["location"].endswith("?saved=1&s=rules-3#rules-3")
    page = _rules_page(client)
    assert "v9.9.9 or newer" in page and "(the current version)" not in page
    assert re.findall(r'id="((?:rules|conduct)-[0-9]+)"', page) == CITED   # anchors unchanged
    (row,) = rdb.audits()
    assert row["action"] == "rules_edit" and row["actor"] == MASTER and row["actor_name"] == "nein"
    assert row["target"] == f"{ED}:rules-3 3.3"
    assert "the current version" in row["old_value"] and "v9.9.9 or newer" in row["new_value"]
    assert rdb.stored()["version"] == 1 and rdb.txns == 1


def test_the_change_log_is_readable_by_any_staff(client, rdb):
    sign_in(client, MASTER, "nein")
    _save(client, _form("conduct-6", body_0="Keep it together."))
    sign_in(client, STAFF)
    page = client.get("/admin/rules").text
    log = page.split('id="rules-log"', 1)[1]
    assert "Changed" in log and "conduct-6 6.1" in log and "nein" in log
    assert "Keep it together." in log and "Maintain control of yourself" in log


def test_add_remove_retitle_and_renumber_each_log_a_row(client, rdb):
    sign_in(client, MASTER)
    r = _save(client, _form("conduct-7", title="7. Penalties", remove_1="1",
                            no_0="7.1a", no_new="7.2", body_new="Repeat offences escalate."))
    assert r.status_code == 303
    acts = sorted(a["action"] for a in rdb.audits())
    assert acts == ["rules_add", "rules_edit", "rules_remove", "rules_retitle"]
    page = _rules_page(client)
    assert '<h3 id="conduct-7">7. Penalties</h3>' in page
    assert "Repeat offences escalate." in page and "Ignorance of the rules" not in page
    assert re.findall(r'id="((?:rules|conduct)-[0-9]+)"', page) == CITED


def test_a_save_that_changes_nothing_writes_nothing(client, rdb):
    sign_in(client, MASTER)
    r = _save(client, _form("rules-1"))
    assert r.status_code == 303 and "saved=same" in r.headers["location"]
    assert rdb.txns == 0 and rdb.audits() == []


def test_a_form_opened_before_another_save_is_refused(client, rdb):
    sign_in(client, MASTER)
    stale = _form("rules-2", body_0="FIRST-EDIT")
    assert _save(client, stale).status_code == 303
    again = dict(stale, body_0="SECOND-EDIT")                     # still carries version 0
    r = _save(client, again)
    assert r.status_code == 409 and "nothing was saved" in r.text
    assert len(rdb.audits()) == 1 and rdb.stored()["version"] == 1
    page = _rules_page(client)
    assert "FIRST-EDIT" in page and "SECOND-EDIT" not in page


def test_markup_is_sanitized_on_save(client, rdb):
    sign_in(client, MASTER)
    _save(client, _form("rules-4", body_0='Report <script>alert(1)</script><a href="javascript:x">here</a>'))
    page = _rules_page(client)
    assert "<script>alert(1)</script>" not in page and "javascript:x" not in page
    assert "Report alert(1)here" in page


@pytest.mark.parametrize("over,msg", [
    ({"anchor": "rules-9"}, "no rules section"),  # an anchor the doc does not have
    ({"body_0": ""}, "needs a number and some text"),
    ({"no_new": "4.9"}, "needs both a number"),
    ({"title": "  "}, "needs a title"),
])
def test_a_bad_form_is_refused_and_writes_nothing(client, rdb, over, msg):
    sign_in(client, MASTER)
    r = _save(client, {**_form("rules-4"), **over})
    assert r.status_code == 400 and msg in r.text
    assert rdb.txns == 0 and rdb.stored() is None


def test_the_anchor_is_not_a_form_field_that_moves_a_section(client, rdb):
    """The form names the section by anchor; nothing in it can rename one."""
    sign_in(client, MASTER)
    _save(client, _form("rules-5", anchor_new="rules-99", title="5. Pauses"))
    assert rules_text.anchors(rules_text.load(ED)[0]) == CITED


def test_a_refused_form_keeps_what_was_typed(client, rdb):
    sign_in(client, MASTER)
    r = _save(client, {**_form("rules-4", body_1="TYPED-AND-KEPT"), "no_new": "4.9"})
    assert r.status_code == 400 and "TYPED-AND-KEPT" in r.text
    stale = _form("rules-2", body_0="FIRST-EDIT")
    _save(client, stale)
    r = _save(client, dict(stale, body_0="LATE-TEXT"))
    assert r.status_code == 409 and "LATE-TEXT" in r.text.split("Your unsaved text", 1)[1]
