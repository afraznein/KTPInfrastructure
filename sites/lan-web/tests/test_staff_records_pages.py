"""Staff log, Captain DMs and Edition and terms: each h1 is its sidebar label,
the Staff log reads in words while its filter still takes the code, Captain DMs
shows a table only for something that went wrong, and each terms form says it
saves itself only. The form actions are the ones these pages always had."""
import ast
import datetime
import re
from pathlib import Path

import pytest

from app import admin_audit, captain_reach, config, db, notify
from conftest import sign_in
from test_admin_audit import as_staff, audit_db  # noqa: F401
from test_registration_terms import MASTER, store  # noqa: F401

APP = Path(__file__).resolve().parents[1] / "app"
TEMPLATES = APP / "templates"
PAGES = ["admin_audit.html", "admin_captain_dms.html", "admin_terms.html"]
STAFF = 218890328273321984


def h1(text):
    return re.search(r"<h1[^>]*>(.*?)</h1>", text, re.S).group(1).strip()


def actions(text):
    return sorted(re.findall(r'<form method="post" action="http://testserver([^"]+)"', text))


@pytest.mark.parametrize("name", PAGES)
def test_no_inline_style_is_left(name):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    assert "<h1" in text                               # control: the file was read
    assert text.count("style=") == 0 and "<style" not in text


# ── Staff log ────────────────────────────────────────────────────────────
def entry(action, target, i=1):
    return {"id": i, "actor": STAFF, "actor_name": "nein", "action": action, "target": target,
            "old_value": None, "new_value": "1", "at": datetime.datetime(2027, 6, 1, 21, 14)}


def log_page(client, audit_db, rows, path="/admin/audit-log"):  # noqa: F811
    audit_db.add("GROUP BY action", [{"action": "team_approve", "n": 1}])
    audit_db.add("COUNT(*) AS n FROM lan_admin_audit", {"n": len(rows)})
    audit_db.add("FROM lan_admin_audit", rows)
    as_staff(audit_db, client)
    r = client.get(path)
    assert r.status_code == 200
    return r.text


def test_the_staff_log_is_named_as_in_the_sidebar(client, audit_db):  # noqa: F811
    text = log_page(client, audit_db, [])
    assert h1(text) == "Logs" and "Staff Action Log" not in text
    assert 'class="on" aria-current="page">Staff changes</a>' in text
    assert "Nothing logged yet." in text


def test_an_action_reads_in_words_with_its_code_as_the_title(client, audit_db):  # noqa: F811
    text = log_page(client, audit_db, [entry("team_approve", "team:12")])
    assert '<td title="team_approve">Approved team</td>' in text
    assert '<option value="team_approve">Approved team (1)</option>' in text


def test_the_filter_still_takes_the_code(client, audit_db):  # noqa: F811
    seen = []
    audit_db.add("COUNT(*) AS n FROM lan_admin_audit WHERE", {"n": 0})
    audit_db.add("FROM lan_admin_audit WHERE", lambda p: (seen.append(p), [])[1])
    log_page(client, audit_db, [], "/admin/audit-log?action=team_approve")
    assert ("team_approve", 50, 0) in seen


def test_team_and_player_targets_are_links(client, audit_db):  # noqa: F811
    text = log_page(client, audit_db, [entry("team_approve", "team:12"),
                                       entry("player_rebind_steam", "player:88", 2),
                                       entry("terms_set", "setting:philly-2027:seats", 3)])
    assert '<a href="http://testserver/admin/registration#team-12">team:12</a>' in text
    assert '<a href="http://testserver/admin/identity/player/88">player:88</a>' in text
    assert ">setting:philly-2027:seats<" in text       # control: any other target stays text


def _logged_codes():
    """Every action code the app writes to the log, read from the calls that write it."""
    where = {"stmt_request": 1, "log_request": 1, "guarded_stmt_request": 1, "setting_change": 1,
             "stmt": 2, "log": 2, "_logged_if": 1, "_guarded": 1, "generate_bracket": 1}
    codes = set()
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and node.name == "generate_bracket":
                codes.update(d.value for d in node.args.defaults
                             if isinstance(d, ast.Constant) and isinstance(d.value, str))
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
            if name in ("stmt", "log") and getattr(getattr(fn, "value", None), "id", None) != "admin_audit":
                continue
            i = where.get(name)
            if i is None or len(node.args) <= i:
                continue
            for sub in ast.walk(node.args[i]):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    codes.add(sub.value)
    return codes


def test_every_logged_action_has_words():
    codes = _logged_codes()
    assert {"team_approve", "player_paid", "player_rebind_steam", "bracket_regenerate"} <= codes
    assert sorted(codes - set(admin_audit.LABELS)) == []


def test_an_unknown_code_still_reads():
    assert admin_audit.label("some_new_thing") == "Some new thing"


# ── Captain DMs ──────────────────────────────────────────────────────────
CAPTAINS = [{"display_name": "Able", "discord_id": 155592212300824576, "team": "Alpha"}]


@pytest.fixture
def dms(monkeypatch):
    from dataclasses import replace
    state = {"posts": [], "refused": []}

    def query_all(sql, params=None):
        if "FROM lan_admins" in sql:
            return [{"discord_id": STAFF, "label": "staff"}]
        if "is_captain = 1" in sql:
            return [dict(c) for c in CAPTAINS]
        if "FROM lan_post_failures" in sql:
            return list(state["posts"])
        if "FROM lan_dm_failures" in sql:
            return list(state["refused"])
        return []
    monkeypatch.setattr(db, "query_all", query_all)
    monkeypatch.setattr(db, "query_one", lambda sql, params=None: None)
    monkeypatch.setattr(config, "settings", replace(config.settings, discord_bot_token="x"))
    monkeypatch.setattr(captain_reach, "_get", lambda path, token: (
        [{"id": "1"}] if path == "/users/@me/guilds" else {"user": {"id": path.rsplit("/", 1)[1]}}))
    monkeypatch.setattr(notify, "_post", lambda *a, **k: False)
    captain_reach.clear_cache()
    yield state
    captain_reach.clear_cache()


def test_with_everyone_reachable_and_nothing_failed_there_is_no_table(client, dms):
    sign_in(client, STAFF)
    text = client.get("/admin/captain-dms").text
    assert h1(text) == "Captain DMs"
    assert "The bot can reach 1 of 1 captain." in text      # control: the check ran
    assert "<table" not in text
    assert "The bot can reach every captain." in text and "No channel post has failed." in text
    assert actions(text) == ["/admin/captain-dms/refresh"]


def test_failed_channel_posts_have_their_own_heading_and_table(client, dms):
    dms["posts"].append({"route": "webhook", "channel_id": None, "code": None, "detail": "URLError",
                         "excerpt": "Doors open", "failed_at": "2027-07-31 13:00:00"})
    sign_in(client, STAFF)
    text = client.get("/admin/captain-dms").text
    head = text.index("<h2>Channel posts that failed")
    assert text.count("<table") == 1 and text.index("<table") > head
    assert "31 Jul 2027, 1:00 PM" in text                   # through when(), not the raw value


# ── Edition and terms ────────────────────────────────────────────────────
def test_the_terms_page_is_named_as_in_the_sidebar_and_each_form_says_what_it_saves(client, store):  # noqa: F811
    sign_in(client, MASTER)
    text = client.get("/admin/terms").text
    assert h1(text) == "Edition and terms" and "Event control" not in text
    assert text.count("Saves this section only.") == 2
    assert actions(text) == ["/admin/terms/edition", "/admin/terms/registration"]
    edition = text[text.index('action="http://testserver/admin/terms/edition"'):]
    button = re.search(r"<button[^>]*>Save edition record</button>", edition).group(0)
    assert 'data-confirm="Save the edition record?' in button


def test_every_terms_field_keeps_its_name(client, store):  # noqa: F811
    sign_in(client, MASTER)
    text = client.get("/admin/terms").text
    names = set(re.findall(r'name="([a-z_]+)"', text))
    assert {"registration", "closes", "roster_max", "team_cap", "seats", "entry_fee", "name",
            "starts_on", "ends_on", "venue_name", "venue_address", "timezone", "map_pool",
            "server_count", "rosters_lock_at"} <= names
