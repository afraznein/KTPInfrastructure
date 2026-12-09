"""The rules page opens with a contents list, and every entry lands on a
heading that exists."""
import re
from pathlib import Path

from test_edition_isolation import _pages


def _page(client, fake_db):
    _pages(fake_db, 10)
    r = client.get("/rules")
    assert r.status_code == 200 and "Code of Conduct" in r.text      # control: the page rendered
    return r.text


def test_every_contents_link_lands_on_an_id(client, fake_db):
    html = _page(client, fake_db)
    toc = re.search(r'<nav class="rules-toc".*?</nav>', html, re.S).group(0)
    targets = re.findall(r'href="#([^"]+)"', toc)
    ids = set(re.findall(r'\sid="([^"]+)"', html))
    assert len(targets) >= 3
    assert [t for t in targets if t not in ids] == []


def test_every_rule_section_is_in_the_contents(client, fake_db):
    html = _page(client, fake_db)
    toc = re.search(r'<nav class="rules-toc".*?</nav>', html, re.S).group(0)
    rest = html.replace(toc, "")
    headings = re.findall(r"<h3[^>]*>(\d+\.[^<]+)</h3>", rest)
    linked = re.findall(r'<h3 id="([^"]+)">\d+\.', rest)
    assert headings and len(linked) == len(headings)     # every numbered section carries an id
    assert sorted(linked) == sorted(re.findall(r'href="#((?:rules|conduct)-[^"]+)"', toc))


def test_the_contents_comes_before_the_first_chapter(client, fake_db):
    html = _page(client, fake_db)
    assert html.index('class="rules-toc"') < html.index('id="format"') < html.index('id="rules"') \
        < html.index('id="conduct"')


# Captains cite these; every one that existed before the layout change still lands.
CITED = ["rules-1", "rules-2", "rules-3", "rules-4", "rules-5",
         "conduct-0", "conduct-1", "conduct-2", "conduct-3", "conduct-5", "conduct-6", "conduct-7"]


def test_the_page_is_named_rules_and_keeps_every_cited_anchor(client, fake_db):
    html = _page(client, fake_db)
    main = html.split("<main", 1)[1]
    assert re.findall(r"<h1[^>]*>([^<]+)</h1>", main) == ["Rules"]
    ids = re.findall(r'id="((?:rules|conduct)-[0-9]+)"', html)
    assert ids == CITED                                  # each once, in order
    assert "format" in set(re.findall(r'\sid="([^"]+)"', html))


def test_rule_numbers_are_not_red(client, fake_db):
    html = _page(client, fake_db)
    css = (Path(__file__).resolve().parents[1] / "app" / "static" / "site.css").read_text(encoding="utf-8")
    rule_no = re.search(r"\.rule-no \{([^}]*)\}", css).group(1)
    assert "var(--muted-foreground)" in rule_no
    assert not re.search(r"red|alert|destructive", rule_no)
    assert html.count('class="rule-no"') >= 30 and 'class="reg-no"' not in html
    assert ">FRI<" not in html and ">SAT<" not in html and ">SUN<" not in html


def test_the_format_carries_the_schedule_essays(client, fake_db):
    html = _page(client, fake_db)
    fmt = html[html.index('id="format"'):html.index('id="rules"')]
    assert "strength of schedule" in fmt and 'id="format-standings"' in fmt and "Buchholz" in fmt
