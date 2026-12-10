"""The two Player identity pages: a search that finds one player fast, and a
player page whose identity changes are labelled, split by what they change and
asked about first. The POST endpoints and their fields are the ones the
identity tests already hold. SQLite stand-in; identifiers are synthetic."""
import re
from html.parser import HTMLParser

from test_identity_fixes import (ALT, D_NEW, D_ONE, PRIMARY, add_alias, cfg, field, post,  # noqa: F401
                                 row, sdb, staff)


class Forms(HTMLParser):
    """Each form's action, attributes and inputs, and which inputs a label names."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.forms, self.label_for, self._form = [], set(), None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._form = {"attrs": a, "inputs": []}
            self.forms.append(self._form)
        elif tag == "label" and a.get("for"):
            self.label_for.add(a["for"])
        elif tag == "input" and self._form is not None:
            self._form["inputs"].append(a)

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None


def body(text):
    """The page's own content, after the sidebar, so a header form cannot count."""
    return text[text.index('<div class="staff-main">'):]


def rows(text):
    return re.findall(r'<tr id="player-(\d+)"', text)


# ── the list ─────────────────────────────────────────────────────────────
def test_without_a_search_every_rostered_player_is_listed(staff, field):
    page = staff.get("/admin/identity")
    assert page.status_code == 200
    assert sorted(rows(page.text)) == sorted([str(field["one"]), str(field["two"])])


def test_a_search_returns_only_the_matching_player(staff, field):
    for q in ("two", "red", "two-discord", "STEAM_0:0:22222"):
        page = staff.get("/admin/identity", params={"q": q})
        assert rows(page.text) == [str(field["two"])], q
        assert "1 of 2 rostered players match" in page.text


def test_a_steamid_matches_in_any_spelling(staff, field):
    # PRIMARY is STEAM_0:1:11111; the universe digit is cosmetic
    page = staff.get("/admin/identity", params={"q": "STEAM_1:1:11111"})
    assert rows(page.text) == [str(field["one"])]


def test_a_search_finds_a_player_by_a_live_alternate(staff, field):
    assert add_alias(staff, field["one"]).status_code == 303
    assert rows(staff.get("/admin/identity", params={"q": ALT}).text) == [str(field["one"])]


def test_a_search_with_no_match_says_so(staff, field):
    page = staff.get("/admin/identity", params={"q": "nobody-by-this-name"})
    assert rows(page.text) == []
    assert "No rostered player matches" in page.text


def test_the_row_link_is_the_players_name_and_fix_is_gone(staff, field):
    page = body(staff.get("/admin/identity").text)
    link = f'href="http://testserver/admin/identity/player/{field["one"]}"'
    assert re.search(re.escape(link) + r">one</a>", page)
    assert ">fix<" not in page and "Event control" not in page


def test_the_alternates_table_shows_only_when_there_is_one(staff, field):
    assert "<th scope=\"col\">Alternate</th>" not in staff.get("/admin/identity").text
    add_alias(staff, field["one"])
    assert "<th scope=\"col\">Alternate</th>" in staff.get("/admin/identity").text


# ── one player ───────────────────────────────────────────────────────────
def test_every_visible_input_on_the_player_page_has_a_label(staff, field):
    add_alias(staff, field["one"])
    f = Forms(body(staff.get(f"/admin/identity/player/{field['one']}").text))
    visible = [i for form in f.forms for i in form["inputs"] if i.get("type") != "hidden"]
    assert visible                                     # control: the parser saw the forms
    assert all(i.get("id") in f.label_for for i in visible), visible
    assert not any(i.get("placeholder") for i in visible)


def test_the_two_identity_changes_are_separate_confirmed_forms(staff, field):
    page = body(staff.get(f"/admin/identity/player/{field['one']}").text)
    assert "Re-bind" not in page
    rebind = [form for form in Forms(page).forms
              if form["attrs"].get("action", "").endswith("/admin/identity/rebind")]
    fields = sorted(i["value"] for form in rebind for i in form["inputs"] if i.get("name") == "field")
    assert fields == ["discord", "steam"]
    for form in rebind:
        assert form["attrs"].get("data-confirm") and "data-confirm-fill" in form["attrs"]
        assert "{value}" in form["attrs"]["data-confirm"]
        names = sorted(i["name"] for i in form["inputs"])
        assert names == ["field", "player_id", "reason", "value"]
    assert PRIMARY in next(f["attrs"]["data-confirm"] for f in rebind
                           if any(i.get("value") == "steam" for i in f["inputs"]))


def test_the_history_comes_before_the_first_form(staff, field):
    page = body(staff.get(f"/admin/identity/player/{field['one']}").text)
    assert page.index("Changes so far") < page.index("<form")


def test_revoking_an_alternate_asks_first(staff, field):
    add_alias(staff, field["one"])
    page = body(staff.get(f"/admin/identity/player/{field['one']}").text)
    [revoke] = [f for f in Forms(page).forms if f["attrs"].get("action", "").endswith("/alias/revoke")]
    assert ALT in revoke["attrs"]["data-confirm"]


def test_each_form_still_changes_the_column_it_always_did(staff, sdb, field):
    pid = field["one"]
    assert post(staff, "/admin/identity/rebind", player_id=pid, field="discord",
                value=D_NEW, reason="lost account").status_code == 303
    assert (row(sdb, pid)["discord_id"], row(sdb, pid)["steam_id"]) == (D_NEW, PRIMARY)
    assert post(staff, "/admin/identity/rebind", player_id=pid, field="steam",
                value="STEAM_0:0:77777", reason="typo").status_code == 303
    assert (row(sdb, pid)["discord_id"], row(sdb, pid)["steam_id"]) == (D_NEW, "STEAM_0:0:77777")
    assert D_ONE != D_NEW                              # control: the discord change was a change


def test_a_change_comes_back_with_a_result_line(staff, field):
    pid = field["one"]
    r = post(staff, "/admin/identity/rebind", player_id=pid, field="discord",
             value=D_NEW, reason="lost account")
    assert r.headers["location"].endswith(f"/admin/identity/player/{pid}?done=discord")
    page = staff.get(r.headers["location"]).text
    assert '<p role="status">Changed the Discord account.' in page
    # control: an unknown token shows nothing rather than echoing it
    assert 'role="status"' not in body(staff.get(f"/admin/identity/player/{pid}?done=<b>x</b>").text)
