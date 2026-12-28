"""One name per page, wording that matches what the code does, and a confirm on
the captain actions a captain cannot take back."""
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
TEMPLATES = APP / "templates"
ROUTES = APP / "routes"


def src(name):
    return (TEMPLATES / name).read_text(encoding="utf-8")


def nav_labels():
    """{url_for name: label} from the shared header, the row and the Event menu."""
    header = src("_site_header.html")
    found = dict(re.findall(r"\('(\w+)', '([^']+)', '\w+'\)", header))
    found.update((n, l) for n, l in re.findall(r"top\(url_for\('(\w+)'\), '([^']+)'", header))
    return found


PAGES = {"announcements": "announcements.html", "seeds": "seeds.html", "mapskip": "mapskip.html",
         "stations": "stations.html", "watch": "watch.html", "checkin": "checkin.html",
         "placements": "placements.html", "demos": "demos.html", "awards": "awards.html",
         "gallery": "gallery.html"}


@pytest.mark.parametrize("route,template", sorted(PAGES.items()))
def test_the_heading_and_tab_title_use_the_nav_label(route, template):
    label = nav_labels()[route]
    html = src(template)
    # An event-day page keeps its public h1 in its public partial; staff see the sidebar's name.
    partial = template.replace(".html", "_public.html")
    public = src(f"_{partial}") if (TEMPLATES / f"_{partial}").exists() else html
    assert re.search(r'<h1 class="chapter-title">([^<]+)</h1>', public).group(1) == label
    assert "{% block title %}" + label + " · " in html


def test_schedule_and_playoffs_share_one_head_named_for_the_open_tab():
    labels = nav_labels()
    head = src("_schedule_head.html")
    named = re.search(r'<h1 class="chapter-title">([^<]+)</h1>', head).group(1)
    assert named == "{{ '%s' if sched_tab == 'bracket' else '%s' }}" % (labels["bracket"], labels["schedule"])
    assert ">Group stage</a>" in head and ">" + labels["bracket"] + "</a>" in head
    for template, tab in (("schedule.html", "schedule"), ("bracket.html", "bracket")):
        html = src(template)
        assert "<h1" not in html
        assert "{% with sched_tab='" + tab + "' %}{% include \"_schedule_head.html\" %}" in html
        assert "{% block title %}" + labels[tab] + " · " in html


def test_held_pages_use_the_nav_label_too():
    labels = set(nav_labels().values())
    held = []
    for p in ROUTES.glob("*.py"):
        held += re.findall(r'held_page\(request, ctx, "([^"]+)"', p.read_text(encoding="utf-8"))
    assert len(held) >= 5, "control: the held pages were found"
    assert set(held) <= labels, set(held) - labels


def test_every_staff_tab_title_names_the_edition():
    titles = [re.search(r"{% block title %}(.*?){% endblock %}", src(p.name)).group(1)
              for p in TEMPLATES.glob("admin*.html") if "{% block title %}" in src(p.name)]
    assert len(titles) >= 8, "control: the staff pages were found"
    for t in titles:
        assert "{{ edition_name() }}" in t, t


@pytest.mark.parametrize("template", ["teams.html", "seeds.html", "mapskip.html"])
def test_no_page_prints_the_request_clock_as_a_content_date(template):
    html = src(template)
    assert "last_updated" not in html and "Pulled:" not in html and "Updated:" not in html


def test_a_captain_confirms_the_team_check_in():
    html = src("_checkin_me.html")
    form = re.search(r"<form[^>]*url_for\('checkin_team'\)[^>]*>", html).group(0)
    assert "data-confirm=" in form


def test_a_rename_is_described_as_held_not_as_a_new_review():
    html = src("_reg_next.html")
    assert "sends it back for review" not in html
    assert "A new team name shows once staff confirm it." in html


def test_the_venue_is_spelled_one_way():
    site = APP.parents[1] / "wsdod" / "design" / "prototype.html"
    files = list(TEMPLATES.glob("*.html")) + list(APP.glob("*.py")) + [site]
    hits = [f.name for f in files if "TAP Esport Center" in f.read_text(encoding="utf-8")]
    assert hits == []


def test_the_staff_sidebar_sits_beside_the_page_body():
    css = (APP / "static" / "site.css").read_text(encoding="utf-8")
    rule = re.search(r"\.staff-shell \{([^}]*)\}", css).group(1)
    assert "grid-template-columns: 200px" in rule
