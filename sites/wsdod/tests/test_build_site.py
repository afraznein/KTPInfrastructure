"""The static build: one edition's header per page, a heading, and sign-in
links that come back to the page they were on.

Run: python -m pytest sites/wsdod/tests -q
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1]


def copy_lan_web_header(root):
    """The header and footer are lan-web's templates, with its shared sheet, script
    and font, read from the sibling app."""
    app = SITE.parent / "lan-web" / "app"
    dst = root.parent / "lan-web" / "app"
    shutil.copytree(app / "templates", dst / "templates", dirs_exist_ok=True)
    shutil.copytree(app / "static", dst / "static", dirs_exist_ok=True)


@pytest.fixture(scope="module")
def build_site():
    spec = importlib.util.spec_from_file_location("build_site", SITE / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    """A real build of the real prototype, into a copy so the checkout's dist/ is untouched."""
    root = tmp_path_factory.mktemp("site")
    for name in ("build_site.py", "design", "sponsors", "lan-stats", "assets"):
        src = SITE / name
        if src.is_dir():
            shutil.copytree(src, root / name)
        elif src.exists():
            shutil.copy2(src, root / name)
    copy_lan_web_header(root)
    subprocess.run([sys.executable, "-I", str(root / "build_site.py")], check=True,
                   capture_output=True, cwd=root)
    return root / "dist"


def test_other_editions_elements_are_dropped_with_their_children(build_site):
    html = ('<nav>\n  <a data-ed="a">A</a>\n  <a data-ed="b">B</a>\n'
            '  <div data-ed="b"><div>nested</div></div>\n  <a data-ed="a b">AB</a>\n'
            '  <img data-ed="b" src="x">\n</nav>\n')
    out = build_site.strip_other_editions(html, "a")
    assert out == '<nav>\n  <a data-ed="a">A</a>\n  <a data-ed="a b">AB</a>\n</nav>\n'


def test_an_unclosed_element_stops_the_build(build_site):
    with pytest.raises(SystemExit):
        build_site.strip_other_editions('<div data-ed="b"><div></div>', "a")


def test_a_data_edition_gets_its_name_as_the_heading(build_site):
    out = build_site.bake_hero_heading('<div id="ed-hero" hidden></div>',
                                       {"markup": False, "name": "Philly <2027>"})
    assert out == '<div id="ed-hero"><h1>Philly &lt;2027&gt;</h1></div>'
    same = '<div id="ed-hero" hidden></div>'
    assert build_site.bake_hero_heading(same, {"markup": True}) == same


TABS = {"2026": ["results", "bracket", "stats", "teams", "awards", "photos", "rules"],
        "2025": ["bracket", "teams", "stats"]}
PAGES = {"index.html": "/", "2026/index.html": "/2026/", "2025/index.html": "/2025/"}
PAGES.update({"%s/%s/index.html" % (y, tab): "/%s/%s/" % (y, tab)
              for y, tabs in TABS.items() for tab in tabs})


def _header(page):
    start = page.index('<nav class="site-nav"')
    return page[start:page.index("</nav>", start)]


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_each_edition_page_has_one_heading_and_one_header(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    eid = re.search(r'<body[^>]*data-edition="([^"]+)"', page).group(1)
    assert page.count('<nav class="site-nav"') == 1
    assert "data-ed=" not in _header(page), "the header is the same on every edition"
    eds = re.findall(r'data-ed="([^"]+)"', page[page.index("</nav>"):])
    assert all(eid in e.split() for e in eds), "another edition's element shipped"
    assert len(re.findall(r"<h1\b", page)) == 1
    assert '<a class="site-brand" href="/"' in _header(page)


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_header_sign_in_and_out_return_to_the_page(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    assert 'href="/login?next=%s"' % PAGES[rel] in page
    assert 'action="/logout?next=%s"' % PAGES[rel] in page


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_every_edition_uses_the_shared_labels_in_order(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    nav = page[page.index('<div class="site-links">'):page.index("</nav>")]
    items = re.findall(r'<summary[^>]*>([^<]+)</summary>|<a\b[^>]*href="([^"]+)"[^>]*>([^<]+)</a>', nav)
    assert [s or (h, t) for s, h, t in items] == [
        "Event", ("/venue", "Venue and travel"), ("/announcements", "News"), ("/free-agents", "Free agents"),
        ("/teams", "Teams"), ("/rules", "Rules"),
        "Archive", ("/", "Philly 2027"), ("/2026/", "Philly 2026"), ("/2025/", "Philly 2025"),
        ("/register", "Manage team"), ("/admin", "Staff"), ("/registration", "Register a team")]


def _edition_data(page, eid):
    block = re.search(r'<script id="editions" type="application/json">(.*?)</script>', page, re.S)
    return json.loads(block.group(1))["editions"][eid]


def _no_scripts(page):
    return re.sub(r"<script\b.*?</script>", "", page, flags=re.S)


def test_home_reads_whole_without_javascript(dist):
    page = (dist / "index.html").read_text(encoding="utf-8")
    ed = _edition_data(page, "philly-2027")
    bare = _no_scripts(page)
    main = bare[bare.index("<main"):bare.index("</main>")]
    assert "need JavaScript" not in bare
    assert re.search(r"<h1[^>]*>World Series of Day of Defeat <span[^>]*>Philly 2027</span></h1>", main)
    assert 'id="ed-hero" data-baked' in main and 'id="edition" class="home-body" data-baked' in main
    line = re.search(r'<ol class="wline"[^>]*>(.*?)</ol>', main, re.S).group(1)
    labels = re.findall(r'class="wl-label"[^>]*>([^<]+)<', line)
    assert labels == [st["label"] for st in ed["stages"]]
    assert re.findall(r'<li class="(\w+)"', line) == [st["state"] for st in ed["stages"]]
    assert line.count('aria-current="step"') == 1
    assert "Last year: Philly 2026" in main and "North Atlantic Treaty Org" in main
    assert 'href="/2026/"' in main


def test_home_states_each_fact_once_with_one_button(dist):
    bare = _no_scripts((dist / "index.html").read_text(encoding="utf-8"))
    main = bare[bare.index("<main"):bare.index("</main>")]
    assert "team cap" not in bare.lower()
    assert len(re.findall(r"\b14\b", bare)) <= 2
    assert re.findall(r"\b14\b", main), "control: the cap is stated on the page"
    assert "sample rows" not in bare and 'id="feedback"' not in bare
    assert len(re.findall(r'class="[^"]*\bbtn\b[^"]*"', main)) == 1
    assert 'class="btn btn--lg" href="/registration">Register a team<' in main
    assert set(re.findall(r'href="(https://discord\.gg/[^"]+)"', bare)) == {
        _edition_data((dist / "index.html").read_text(encoding="utf-8"), "philly-2027")["discord"]}
    for gone in ("statstrip", "What publishes here", "Getting there", "hero-links"):
        assert gone not in main


def test_the_edition_script_leaves_a_baked_home_alone(dist):
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert '} else if (!edHero.hasAttribute("data-baked")) {' in js


def test_home_degrades_to_the_teams_link_until_the_feed_answers(dist):
    """The live teams and news are filled by /api/home. Built, the page carries
    the note and the link, with the live slots empty and hidden."""
    bare = _no_scripts((dist / "index.html").read_text(encoding="utf-8"))
    main = bare[bare.index("<main"):bare.index("</main>")]
    field = re.search(r'<div id="home-field" data-feed="/api/home">(.*?)</div>', main, re.S).group(1)
    assert '<p class="home-count" hidden></p>' in field
    assert '<ul class="home-teams" hidden></ul>' in field
    assert 'class="home-note">A team is listed' in field and '<a href="/teams">All teams</a>' in field
    news = re.search(r'<div class="home-news" id="home-news" hidden>(.*?)</div>', main, re.S).group(1)
    assert "<ul></ul>" in news and '<a href="/announcements">All news</a>' in news
    assert main.index('id="home-field"') < main.index('id="home-news"') < main.index("Last year:")
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert 'document.getElementById("home-field")' in js and 'credentials: "omit"' in js
    assert "j.edition !== page" in js and "innerHTML" not in js[js.index('getElementById("home-field")'):]


def test_the_hero_and_timeline_can_follow_the_event(dist):
    """The built hero says "Register a team"; /api/home's state replaces it once
    sign-ups close, and the script needs the timeline's steps in this order."""
    page = (dist / "index.html").read_text(encoding="utf-8")
    line = re.search(r'<ol class="wline".*?</ol>', page, re.S).group(0)
    assert re.findall(r'class="wl-label"[^>]*>([^<]+)<', line) == [
        "Registration", "Field set", "Group stage", "Playoffs", "Champion"]
    js = (dist / "assets/site.js").read_text(encoding="utf-8")
    assert 'STAGES = ["registration", "field", "group", "playoffs", "done"]' in js
    assert 'typeof j.registration_open !== "boolean"' in js and '"See the teams"' in js


def test_home_facts_are_built_and_marked_for_the_feed(dist):
    """The dates, venue, fee and close date read from /api/home. Built, the page
    states the static facts, so with no script or no answer it still reads whole."""
    bare = _no_scripts((dist / "index.html").read_text(encoding="utf-8"))
    main = bare[bare.index("<main"):bare.index("</main>")]
    facts = re.search(r'<dl class="dl" id="home-facts">(.*?)</dl>', main, re.S).group(1)
    assert '<dt>Venue</dt><dd data-fact="venue">TAP Esports Center, Chinatown</dd>' in facts
    assert '<dt>Teams</dt><dd data-fact="teams">up to 14, with up to 8 players each</dd>' in facts
    assert "up to 12" not in main
    assert re.search(r'<p class="home-unsettled" data-dated="[^"]+">The dates aren', main)
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    live = js[js.index('getElementById("home-field")'):]
    for needle in ('getElementById("home-facts")', 'querySelector(".home-unsettled")',
                   'querySelector(".home-address")', "showEvent(j.event, j.cap)"):
        assert needle in live, needle
    assert "innerHTML" not in live


def test_home_tells_teams_the_first_match_is_friday(dist):
    page = (dist / "index.html").read_text(encoding="utf-8")
    line = re.search(r'<ol class="wline".*?</ol>', page, re.S).group(0)
    assert re.findall(r'class="wl-note">([^<]+)<', line)[2:] == [
        "Friday evening and Saturday", "Saturday evening and Sunday"]
    assert ('<dd data-fact="first_match">Round 1 starts Friday at 7:00 PM. Times can still move.</dd>'
            in _no_scripts(page))
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert 'fact(dl, "first_match", "First match", ev.first_match)' in js


def test_the_2026_awards_page_says_a_vote_was_held(dist):
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert "being configured" not in js
    assert "Four awards went to a player vote; the results are below." in js
    page = (dist / "2026" / "awards" / "index.html").read_text(encoding="utf-8")
    assert "These need a vote" not in page and ">Player votes</h3>" in page
    data = json.loads(re.search(r'id="awards-data"[^>]*>(.*?)</script>', page, re.S).group(1))
    assert len(data["vote"]) == len(data["ballots"]) == 4


def test_home_body_marks_only_the_facts_that_name_one(build_site):
    body = build_site.home_body({"settled": [{"k": "Venue", "v": "A & B", "fact": "venue"},
                                             {"k": "Entry", "v": "by invite"}],
                                 "unsettled": "Dates to come.", "dated": "Watch News."})
    assert '<dd data-fact="venue">A &amp; B</dd>' in body and "<dd>by invite</dd>" in body
    assert '<p class="home-unsettled" data-dated="Watch News.">Dates to come.</p>' in body
    assert 'data-dated' not in build_site.home_body({"unsettled": "Dates to come."})


def test_an_edition_without_a_feed_keeps_the_plain_note(build_site):
    ed = {"teams_note": "Listed once approved."}
    plain = build_site.home_body(ed)
    assert "data-feed" not in plain and "home-news" not in plain and "home-count" not in plain
    assert '<a href="/teams">All teams</a>' in plain
    live = build_site.home_body({**ed, "feed": "/api/home"})
    assert 'data-feed="/api/home"' in live and 'id="home-news" hidden' in live


def test_the_weekend_line_runs_in_order(build_site):
    line = build_site.weekend_line([
        {"label": "A", "href": "/a", "state": "done"},
        {"label": "B & C", "note": "now", "href": "/b", "state": "now"},
        {"label": "D"}])
    assert re.findall(r'<li class="(\w+)"', line) == ["done", "now", "next"]
    assert "B &amp; C" in line and line.count("wl-end") == 1
    for bad in ([{"label": "A", "state": "next"}, {"label": "B", "state": "done"}],
                [{"label": "A", "state": "now"}, {"label": "B", "state": "now"}],
                [{"label": "A", "state": "later"}]):
        with pytest.raises(SystemExit):
            build_site.weekend_line(bad)


def test_home_keeps_the_public_staff_block_as_one_line(dist):
    page = (dist / "index.html").read_text(encoding="utf-8")
    sec = re.search(r'<section id="staff-admin"[^>]*>(.*?)</section>', page, re.S).group(1)
    assert sec.count("<p") == 1 and 'id="staff-signin"' in sec and 'href="/admin"' in sec
    assert "staff-audit" not in page and "staff-caps" not in page


@pytest.mark.parametrize("rel", sorted(PAGES))
def test_feedback_left_the_edition_pages_for_its_own_page(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    assert 'id="feedback"' not in page and 'href="#feedback"' not in page
    assert '<a href="/feedback">Feedback</a>' in page[page.index('<footer class="site-foot">'):]
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert 'location.hash === "#feedback"' in js and 'location.replace("/feedback")' in js


def test_the_edition_filter_is_exercised(dist):
    """Control for the heading test: some page of each archive still carries
    edition-marked elements, so 'no other edition's element' is not vacuous."""
    for year in TABS:
        pages = [(dist / year / "index.html")] + [dist / year / t / "index.html" for t in TABS[year]]
        assert any('data-ed="' in p.read_text(encoding="utf-8") for p in pages), year


# The single archive page's in-page anchors, as the "On this page" row and the
# 2025 edition module named them before the split.
OLD_ANCHORS = {
    "2026": {"event": "", "teams": "teams", "results": "results", "stats": "stats",
             "awards": "awards", "rules": "rules", "archive": "photos", "staff-sec": ""},
    "2025": {"ed-record": "", "ed-results": "", "ed-purse": "", "ed-credits": "",
             "ed-teams": "teams", "ed-bracket": "bracket", "stats-25": "stats"},
}


def _forward_map(page):
    m = re.search(r"var m = (\{.*?\}), h = location\.hash", page)
    assert m, "the overview carries the old-anchor forwarder"
    return json.loads(m.group(1))


@pytest.mark.parametrize("year", sorted(OLD_ANCHORS))
def test_every_old_anchor_still_lands(dist, year):
    page = (dist / year / "index.html").read_text(encoding="utf-8")
    fwd = _forward_map(page)
    assert len(fwd) > len([t for t in OLD_ANCHORS[year].values() if t]), "control: inner ids forward too"
    for anchor, tab in OLD_ANCHORS[year].items():
        if not tab:
            assert 'id="%s"' % anchor in page and anchor not in fwd, anchor
            continue
        assert fwd[anchor] == [tab + "/", False], anchor
        assert 'id="%s"' % anchor in (dist / year / tab / "index.html").read_text(encoding="utf-8")
    for anchor, (to, keep) in fwd.items():
        assert 'id="%s"' % anchor not in page, "forwarding an id the overview still holds"
        assert 'id="%s"' % anchor in (dist / year / to / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("year", sorted(TABS))
def test_each_archive_page_has_the_tab_row_with_itself_current(dist, year):
    for tab in [""] + TABS[year]:
        path = dist / year / tab / "index.html" if tab else dist / year / "index.html"
        page = path.read_text(encoding="utf-8")
        row = re.search(r'<nav class="arc-tabs"[^>]*>(.*?)</nav>', page).group(1)
        links = re.findall(r'<a href="([^"]+)"([^>]*)>', row)
        assert len(links) == len(TABS[year]) + 1
        current = [h for h, attrs in links if 'aria-current="page"' in attrs]
        assert current == (["../%s/" % tab] if tab else ["./"])
        for href, _attrs in links:
            assert (path.parent / href / "index.html").resolve().exists(), (path, href)
        assert 'class="onpage' not in page


def test_2026_overview_leads_with_the_champion_and_is_light(dist):
    page = (dist / "2026" / "index.html").read_text(encoding="utf-8")
    assert len(page.encode("utf-8")) < 60 * 1024
    after = page[page.index("<h1"):]
    after = after[:after.index("</p>")]
    assert "North Atlantic Treaty Org" in after
    blocks = re.findall(r'<script id="([^"]+)" type="application/json">', page)
    assert blocks == ["editions"], "the stats data ships on the Stats page only"
    stats = (dist / "2026" / "stats" / "index.html").read_text(encoding="utf-8")
    assert 'id="lan-data"' in stats and 'id="lanboard-data"' in stats
    for tab in TABS["2026"]:
        if tab != "stats":
            other = (dist / "2026" / tab / "index.html").read_text(encoding="utf-8")
            assert 'id="lan-data"' not in other and 'id="lanboard-data"' not in other, tab


def test_2026_pages_use_the_site_s_words(dist):
    pages = list((dist / "2026").rglob("*.html"))
    assert len(pages) > 100, "control: the match pages are in the sweep"
    for p in pages:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"compan", text, re.I), p
        assert "order of battle" not in text and "LAN command" not in text, p


def test_2025_is_philly_2025_with_one_short_note(dist):
    pages = [dist / "2025" / "index.html"] + [dist / "2025" / t / "index.html" for t in TABS["2025"]]
    first = pages[0].read_text(encoding="utf-8")
    assert re.search(r"<h1[^>]*>([^<]*)</h1>", first).group(1) == "Philly 2025"
    after = first[first.index("</h1>"):]
    assert "G.SKILL" in after[:after.index('<ol class="arc-line"')]
    for p in pages:
        text = p.read_text(encoding="utf-8")
        assert "DoD LAN 2025" not in text
        assert text.count("note-box") <= 1, p
    stats = (dist / "2025" / "stats" / "index.html").read_text(encoding="utf-8")
    assert "How these numbers were made" in stats and "Jane" in stats
    # The rows link to their player through the roster's SteamIDs; the ids stay off the page.
    assert '"people":[' in stats
    assert "detailRow25" in (dist / "assets" / "site.js").read_text(encoding="utf-8")
    roster = json.loads((SITE / "lan-stats" / "philly-2025.json").read_text(encoding="utf-8"))
    ids = [p["steam_id"] for t in roster["teams"] for p in t["players"] if p.get("steam_id")]
    assert ids and not [i for i in ids if i in stats]
    # The edition module leaves a built page alone; the record is in the markup.
    assert _edition_data(first, "philly-2025")["markup"] is True
    assert "teams" not in _edition_data(first, "philly-2025")
    assert (dist / "2025" / "teams" / "index.html").read_text(encoding="utf-8").count("teamcard") >= 12


def test_every_match_address_still_answers(dist):
    slugs = json.loads((SITE / "lan-stats" / "match-slugs.json").read_text(encoding="utf-8"))
    assert slugs, "control: there are matches to check"
    for mid, slug in slugs.items():
        page = (dist / "2026" / "match" / slug / "index.html").read_text(encoding="utf-8")
        assert 'href="../../results/"' in page and "#results" not in page
        for old in ("2026/match/%s" % mid, "match/%s" % slug, "match/%s" % mid):
            assert (dist / old / "index.html").exists(), old
    results = (dist / "2026" / "results" / "index.html").read_text(encoding="utf-8")
    linked = set(re.findall(r'<a href="\.\./match/([^/"]+)/">', results))
    assert linked == set(slugs.values()), "the match log links every match page from its new home"


def test_home_address_opens_the_venue_page(dist):
    main = _no_scripts((dist / "index.html").read_text(encoding="utf-8"))
    main = main[main.index("<main"):main.index("</main>")]
    assert '<a class="home-address" href="/venue">924 Cherry St, Philadelphia</a>' in main
    assert "google.com/maps" not in main and "(map)" not in main


ARCHIVE_PAGES = sorted(p for p in PAGES if p != "index.html")


@pytest.mark.parametrize("rel", ARCHIVE_PAGES)
def test_archive_tabs_state_facts_as_sentences(dist, rel):
    page = (dist / rel).read_text(encoding="utf-8")
    assert re.search(r'<body[^>]*\bclass="arc-page"', page)
    bare = re.sub(r"<!--.*?-->", "", _no_scripts(page), flags=re.S)
    main = bare[bare.index("<main"):bare.index("</main>")]
    assert "<h1>" in main, "control: the page has a body to check"
    assert "&middot;" not in main and "\u00b7" not in main
    assert "FINISHED" not in main


def test_the_stats_notes_follow_the_board(dist):
    page = (dist / "2026" / "stats" / "index.html").read_text(encoding="utf-8")
    table, notes = page.index('id="lb-table"'), page.index('class="stats-notes"')
    assert table < notes
    assert page.index("One formula, three fields") > table
    assert page.index('class="daytabs three"') < table, "control: the view switch is above the table"


def test_home_has_a_hidden_next_match_slot_filled_from_the_session(dist):
    main = (dist / "index.html").read_text(encoding="utf-8")
    slot = re.findall(r'<aside class="next-match" id="home-next"[^>]*>', main)
    assert len(slot) == 1 and " hidden" in slot[0]
    assert main.index('id="home-next"') < main.index('class="wline"'), "above the weekend line"
    for rel in ("2026/index.html", "2025/index.html"):
        assert 'id="home-next"' not in (dist / rel).read_text(encoding="utf-8")
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    block = js[js.index('getElementById("home-next")'):]
    assert "v.s.next_match" in block and 'class="btn' not in block and '"btn' not in block


def _filters(page):
    row = page.split('class="filters filter-row"', 1)[1].split("</div>", 1)[0]
    return re.findall(r'<span class="filter-label">([^<]+)</span>\s*<select id="([^"]+)">', row)


def test_the_stats_filters_are_one_row_of_selects(dist):
    page = (dist / "2026" / "stats" / "index.html").read_text(encoding="utf-8")
    assert _filters(page) == [("Position", "lb-rolechips"), ("Team", "lb-teamchips"),
                              ("Style", "lb-stylechips"), ("Map", "lb-mapchips")]
    old = (dist / "2025" / "stats" / "index.html").read_text(encoding="utf-8")
    assert _filters(old) == [("Position", "rolechips-25"), ("Team", "teamchips-25"),
                             ("Map", "mapchips-25")]
    for p in (page, old):
        assert 'class="chipgroup"' not in p and 'class="chipslot"' not in p
    script = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    assert 'el("button", "chip"' not in script
    assert script.count("function fill(sel, allLabel, items, current, onPick)") == 2, \
        "control: both boards' renderers shipped"


def test_the_archive_photos_link_nowhere_and_each_shows_once(dist):
    """The file host no longer has the full-size files, so a link to one is a 404."""
    page = (dist / "2026" / "photos" / "index.html").read_text(encoding="utf-8")
    raw = re.search(r'id="uploads"[^>]*>(.*?)</script>', page, re.S).group(1)
    photos = json.loads(raw)["photos"]
    assert photos and all(p["thumb"] and "url" not in p for p in photos)
    captions = [p["c"] for p in photos]
    assert len(captions) == len(set(captions))
    js = (dist / "assets" / "site.js").read_text(encoding="utf-8")
    grid = js[js.index("getElementById('photogrid')"):js.index("getElementById('uploadtable')")]
    assert "createElement('img')" in grid and "p.url" not in grid


def test_no_page_is_built_at_an_old_edition_address(dist):
    """lan-web answers those with a redirect; a page there would be listed twice."""
    for old in ("next", "2026/next", "2026/2025"):
        assert not (dist / old).exists(), old
    assert (dist / "2025" / "index.html").exists() and (dist / "2026" / "index.html").exists()


def test_a_finished_editions_photos_page_offers_no_upload(dist):
    """Uploads file into the running edition, so the 2026 archive keeps its photos
    and demos but loses the two forms that would file new ones under 2027."""
    page = (dist / "2026" / "photos" / "index.html").read_text(encoding="utf-8")
    assert 'id="photogrid"' in page and 'id="uploadtable"' in page, "control: the record is still there"
    for gone in ('id="photo-form"', 'id="demo-form"', "Add to the record", "upload-forms"):
        assert gone not in page
    proto = (SITE / "design" / "prototype.html").read_text(encoding="utf-8")
    assert proto.count("<!--upload-forms-->") == 1 and 'id="photo-form"' in proto, \
        "control: the prototype still carries the block the build strips"
    for year in TABS:
        for p in [dist / year / "index.html"] + [dist / year / t / "index.html" for t in TABS[year]]:
            assert 'id="photo-form"' not in p.read_text(encoding="utf-8"), p


def test_the_upload_strip_refuses_a_form_outside_the_block(build_site):
    with pytest.raises(SystemExit):
        build_site.strip_upload_forms('<!--upload-forms--><p></p><!--/upload-forms--><form id="demo-form"></form>')
    assert build_site.strip_upload_forms('a<!--upload-forms--><form id="photo-form"></form><!--/upload-forms-->b') == "ab"
