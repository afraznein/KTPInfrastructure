"""The rules page opens with a contents list, and every entry lands on a
heading that exists."""
import re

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
