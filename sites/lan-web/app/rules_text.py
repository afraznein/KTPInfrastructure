"""The tournament rules and code of conduct: read, sanitized, edited, logged.

The text lives in lan_rules, one row per edition. Until master staff first save
an edition's rules, the page shows the text shipped in rules_default.json. Each
section's anchor (rules-3, conduct-5) is a fixed key, never an edited field, so
every link a captain has cited keeps landing. Every change is a staff-log row
written in the same transaction as the text it changes."""
from __future__ import annotations

import copy
import html
import json
from html.parser import HTMLParser
from pathlib import Path

from . import admin_audit, db, schedule as sched

DEFAULT_PATH = Path(__file__).with_name("rules_default.json")

TITLE_MAX = 120
NO_MAX = 16
BODY_MAX = 4000
FIRST_ROUND = "find Nein before the first round"
ACTIONS = ("rules_edit", "rules_add", "rules_remove", "rules_retitle")


def default_doc() -> dict:
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def shipped_doc() -> dict:
    """The default as the running edition reads it: the AntiCheat setup deadline
    names the day only when group play opens before the group day."""
    text = DEFAULT_PATH.read_text(encoding="utf-8")
    early = sched.round_days()
    if early:
        day = min(early.values()).strftime("%A")
        text = text.replace(FIRST_ROUND, f"find Nein before {day}'s first round")
    return json.loads(text)


def _row(edition: str):
    try:
        return db.query_one("SELECT doc, version FROM lan_rules WHERE edition=%s", (edition,))
    except Exception:
        return None


def load(edition: str) -> tuple[dict, int]:
    """(doc, version). Version 0 is the shipped default. A stored doc that cannot
    be read falls back to the default rather than blanking the rules page."""
    row = _row(edition)
    if row and row.get("doc"):
        try:
            doc = json.loads(row["doc"])
            if anchors(doc) == anchors(default_doc()):
                return doc, int(row.get("version") or 0)
        except (ValueError, TypeError):
            pass
    return shipped_doc(), int((row or {}).get("version") or 0)


def anchors(doc: dict) -> list[str]:
    return [s["anchor"] for p in doc["parts"] for s in p["sections"]]


def section(doc: dict, anchor: str):
    return next((s for p in doc["parts"] for s in p["sections"] if s["anchor"] == anchor), None)


# ── markup ────────────────────────────────────────────────────────────────
ALLOWED = {"strong", "em", "code", "ul", "ol", "li", "br", "a"}
VOID = {"br"}


def _safe_href(href: str | None) -> str | None:
    h = (href or "").strip()
    if h.startswith(("https://", "http://", "/", "#")) and not h.startswith("//"):
        return h
    return None


class _Clean(HTMLParser):
    """Keeps the few tags a rule uses; any other tag is dropped and its text kept."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.open: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED:
            return
        if tag == "a":
            href = _safe_href(dict(attrs).get("href"))
            if href is None:
                return
            self.out.append(f'<a href="{html.escape(href, quote=True)}">')
        else:
            self.out.append(f"<{tag}>")
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag in VOID:
            self.out.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in self.open:
            while self.open:
                t = self.open.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break

    def handle_data(self, data):
        self.out.append(html.escape(data, quote=False))

    def result(self) -> str:
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        return "".join(self.out)


def clean(markup: str) -> str:
    """A rule body reduced to strong, em, code, lists, line breaks and plain links."""
    p = _Clean()
    p.feed(markup or "")
    p.close()
    return p.result().strip()


# ── editing ───────────────────────────────────────────────────────────────
class EditError(ValueError):
    pass


def _one_line(v, limit: int) -> str:
    return " ".join(str(v or "").split())[:limit]


def apply_section(doc: dict, anchor: str, form) -> tuple[dict, list[tuple[str, str, str | None, str | None]]]:
    """The doc with one section's form applied, and the changes it makes as
    (action, target, old, new). The form carries one row per existing rule, in
    order (no_<i>, body_<i>, remove_<i>), a title, and one optional new rule."""
    new_doc = copy.deepcopy(doc)
    sec = section(new_doc, anchor)
    if sec is None:
        raise EditError("There is no rules section with that anchor.")
    changes = []
    title = _one_line(form.get("title"), TITLE_MAX)
    if not title:
        raise EditError("A section needs a title.")
    if title != sec["title"]:
        changes.append(("rules_retitle", anchor, sec["title"], title))
        sec["title"] = title
    kept = []
    for i, rule in enumerate(sec["rules"]):
        was = f'{rule["no"]} {rule["body"]}'
        if form.get(f"remove_{i}"):
            changes.append(("rules_remove", f'{anchor} {rule["no"]}', was, None))
            continue
        no = _one_line(form.get(f"no_{i}"), NO_MAX)
        body = clean(form.get(f"body_{i}") or "")
        if not no or not body:
            raise EditError(f'Rule {rule["no"]} needs a number and some text; tick Remove to delete it.')
        if len(body) > BODY_MAX:
            raise EditError(f"Rule {no} is longer than {BODY_MAX} characters.")
        if (no, body) != (rule["no"], rule["body"]):
            changes.append(("rules_edit", f"{anchor} {no}", was, f"{no} {body}"))
        kept.append({"no": no, "body": body})
    no = _one_line(form.get("no_new"), NO_MAX)
    body = clean(form.get("body_new") or "")
    if no or body:
        if not no or not body:
            raise EditError("A new rule needs both a number and its text.")
        if len(body) > BODY_MAX:
            raise EditError(f"Rule {no} is longer than {BODY_MAX} characters.")
        changes.append(("rules_add", f"{anchor} {no}", None, f"{no} {body}"))
        kept.append({"no": no, "body": body})
    sec["rules"] = kept
    return new_doc, changes


class Stale(Exception):
    """Someone saved the rules after this form was opened."""


def save(request, edition: str, base_version: int, doc: dict, changes) -> int:
    """Write the doc and its staff-log rows in one transaction, only if the stored
    version is still the one the form was opened on. Returns the new version."""
    _doc, now = load(edition)
    if now != base_version:
        raise Stale()
    guard = "edition=%s AND version=%s"
    stmts = [("INSERT IGNORE INTO lan_rules (edition, doc, version) VALUES (%s, NULL, 0)", (edition,))]
    stmts += [admin_audit.guarded_stmt_request(request, action, f"{edition}:{target}", old, new,
                                               table="lan_rules",
                                               where=guard, where_params=(edition, base_version))
              for action, target, old, new in changes]
    stmts.append(("UPDATE lan_rules SET doc=%s, version=version+1, updated_by=%s, "
                  "updated_at=CURRENT_TIMESTAMP WHERE " + guard,
                  (json.dumps(doc, ensure_ascii=False), _actor(request), edition, base_version)))
    db.execute_all(stmts)
    _doc, after = load(edition)
    if after != base_version + 1:
        raise Stale()
    return after


def _actor(request):
    from .auth import SESSION_ID
    return request.session.get(SESSION_ID)


def history(edition: str, limit: int = 100) -> list[dict]:
    """This edition's newest rules changes from the staff log, for the editor page."""
    marks = ",".join(["%s"] * len(ACTIONS))
    try:
        rows = db.query_all(
            "SELECT id, actor, actor_name, action, target, old_value, new_value, at "
            f"FROM lan_admin_audit WHERE action IN ({marks}) AND target LIKE %s "
            "ORDER BY id DESC LIMIT %s",
            (*ACTIONS, edition.replace("%", r"\%").replace("_", r"\_") + ":%", int(limit)))
    except Exception:
        return []
    for r in rows:
        r["where"] = (r.get("target") or "").split(":", 1)[-1]
    return rows
