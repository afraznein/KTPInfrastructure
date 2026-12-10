"""The check-in and schedule pages hold to the staff pages' rule: every control
has a name a screen reader can say, and column headers are scoped headers."""
import re

import pytest

from test_staff_a11y_confirms import TEMPLATES, scan

PAGES = [TEMPLATES / "_checkin_public.html", TEMPLATES / "schedule.html", TEMPLATES / "stations.html"]


def thead_cells(text):
    return [c for head in re.findall(r"<thead>.*?</thead>", text, re.S)
            for c in re.findall(r"<t[dh]\b[^>]*>", head)]


@pytest.mark.parametrize("tpl", PAGES[:2], ids=lambda p: p.name)
def test_every_control_has_a_name(tpl):
    assert scan(tpl).unnamed == []


@pytest.mark.parametrize("tpl", PAGES[:2], ids=lambda p: p.name)
def test_column_headers_are_scoped_headers(tpl):
    cells = thead_cells(tpl.read_text(encoding="utf-8"))
    assert cells, "no table header found: the check would pass on nothing"
    assert all(c.startswith("<th") and 'scope="col"' in c for c in cells), cells


def test_the_header_check_catches_a_styled_row_of_tds():
    # control: the old regex missed <tr style=...><td>; this one does not
    bad = '<table><thead><tr style="x"><td style="y">Match</td></tr></thead></table>'
    assert thead_cells(bad) == ['<td style="y">']


def test_the_featured_server_picker_is_labelled():
    text = PAGES[2].read_text(encoding="utf-8")
    assert '<label for="featured-server"' in text and '<select id="featured-server" name="server">' in text
