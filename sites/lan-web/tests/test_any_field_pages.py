"""The schedule and bracket pages render for generated field sizes."""
import re

import pytest


def _field(fake_db, n):
    teams = [{"id": 100 + s, "name": f"Team {s}", "tag": f"T{s}", "seed": s} for s in range(1, n + 1)]
    (fake_db
     .add("COUNT(*) AS c FROM lan_teams", {"c": n})
     .add("COUNT(*) AS n FROM lan_teams", {"n": n})
     .add("WHERE seed IS NOT NULL", teams)
     .add("FROM lan_teams", teams)
     .add("FROM lan_schedule", [])
     .add("FROM lan_bracket", [])
     .add("FROM lan_settings", None))
    return fake_db


@pytest.mark.parametrize("n", [4, 7, 13, 16, 20, 24])
def test_bracket_page_renders_every_round(client, fake_db, n):
    _field(fake_db, n)
    r = client.get("/bracket")
    assert r.status_code == 200, r.text[:400]
    from app import bracket as B
    lay = B.layout_for(n)
    assert r.text.count('class="bkt-card"') == len(lay["matches"])
    for title in {B.stage_title(m["stage"]) for m in lay["matches"] if m["bracket"] == "upper"}:
        assert f'<div class="bkt-round-head">{title}' in r.text or title == B.first_round_name(n)
    servers = re.findall(r'<option value="(\d+)"[^>]*>Server', r.text)
    assert not servers or max(map(int, servers)) == 9


@pytest.mark.parametrize("n", [5, 10, 20, 24])
def test_schedule_page_renders(client, fake_db, n):
    _field(fake_db, n)
    r = client.get("/schedule")
    assert r.status_code == 200, r.text[:400]
    from app import schedule as S
    assert f"{n} teams" in r.text
    for label in S.slot_times(n).values():
        assert label in r.text


# ── Schedule and Playoffs: one head, two tabs, one note at most ─────────
@pytest.mark.parametrize("path,tab", [("/schedule", "Group stage"), ("/bracket", "Playoffs")])
def test_schedule_and_playoffs_carry_one_head(client, fake_db, path, tab):
    _field(fake_db, 10)
    html = client.get(path).text
    main = html.split("<main", 1)[1]
    assert re.findall(r"<h1[^>]*>([^<]+)</h1>", main) == ["Playoffs" if path == "/bracket" else "Schedule"]
    assert re.search(r'<a href="[^"]+" aria-current="page">' + tab + "</a>", main)
    assert main.count("pending-note") <= 1


def test_the_schedule_leaves_the_format_essays_to_the_rules(client, fake_db):
    _field(fake_db, 10)
    html = client.get("/schedule").text.lower()
    assert "strength of schedule" not in html and "why this schedule" not in html
    assert 'href="http://testserver/rules#format"' in html
    assert "strength of schedule" in client.get("/rules").text      # the essays moved, not vanished
