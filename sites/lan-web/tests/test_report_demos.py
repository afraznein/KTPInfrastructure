"""A report page lists the demos uploaded against the game or series it was
linked to. Every identifier here is synthetic."""
import pytest

from test_match_reports import EDITION, KEY, arm_report_tables, pages  # noqa: F401

DEMO = {"id": 7, "alias": "Ash", "original_filename": "hltv_KTP1.dem",
        "size_bytes": 5 * 1048576, "team_name": "Red Squad"}


def public(fdb, schedule_id=None, bracket_id=None):
    base = fdb.report_rule

    def row(params, released):
        r = base(params, released)
        if r is not None:
            r.update(schedule_id=schedule_id, bracket_id=bracket_id)
        return r

    fdb.report_rule = row
    arm_report_tables(fdb)
    fdb.flags["stats_published"] = "1"
    fdb.released = "2027-07-31 23:00:00"


def test_a_scheduled_game_lists_its_demos(client, pages):  # noqa: F811
    public(pages, schedule_id=41)
    reads = []
    pages.add("FROM lan_demos d LEFT JOIN lan_teams t",
              lambda p: reads.append(p) or [DEMO])
    page = client.get(f"/reports/{KEY}/").text
    assert reads == [(EDITION, 41)]
    assert "/demos/7/download" in page and "hltv_KTP1.dem" in page and "5.0 MB" in page
    assert "Attached to the series" not in page


@pytest.mark.parametrize("section", ["weapons/", "duels/"])
def test_every_section_carries_the_demos(client, pages, section):  # noqa: F811
    public(pages, schedule_id=41)
    pages.add("FROM lan_demos d LEFT JOIN lan_teams t", [DEMO])
    assert "/demos/7/download" in client.get(f"/reports/{KEY}/{section}").text


def test_a_playoff_map_lists_the_series_demos_by_bracket_row(client, pages):  # noqa: F811
    public(pages, bracket_id=9)
    seen = []
    pages.add("FROM lan_demos d LEFT JOIN lan_teams t",
              lambda p: seen.append(p) or [DEMO])
    page = client.get(f"/reports/{KEY}/").text
    assert seen == [(EDITION, 9)]
    assert "/demos/7/download" in page and "Attached to the series" in page


def test_the_bracket_read_joins_on_the_edition_and_key():
    from app import demos
    calls = []
    orig = demos.db.query_all
    demos.db.query_all = lambda sql, params=None: calls.append((" ".join(sql.split()), params)) or []
    try:
        demos.for_report(EDITION, None, 9)
        demos.for_report(EDITION, 41, None)
        assert demos.for_report(EDITION, None, None) == []
    finally:
        demos.db.query_all = orig
    (bsql, bp), (ssql, sp) = calls
    assert "b.edition = d.edition AND b.mkey = d.bracket_mkey" in bsql and "b.id=%s" in bsql
    assert "d.schedule_id=%s" in ssql and "lan_bracket" not in ssql
    assert bp == (EDITION, 9) and sp == (EDITION, 41)
    assert all("d.edition=%s AND d.stored_name IS NOT NULL" in s for s, _ in calls)


def test_a_linked_match_with_no_demo_says_so(client, pages):  # noqa: F811
    public(pages, schedule_id=41)
    pages.add("FROM lan_demos d LEFT JOIN lan_teams t", [])
    page = client.get(f"/reports/{KEY}/").text
    assert "No demo is attached to this match yet" in page and "/download" not in page


def test_an_unlinked_report_reads_no_demos_and_points_to_the_archive(client, pages):  # noqa: F811
    public(pages)
    reads = []
    pages.add("FROM lan_demos", lambda p: reads.append(p) or [DEMO])
    page = client.get(f"/reports/{KEY}/").text
    assert reads == [] and "not tied to a scheduled match" in page and '/demos">demos page</a>' in page


def test_a_failed_demo_read_leaves_the_report_up(client, pages):  # noqa: F811
    public(pages, schedule_id=41)

    def boom(p):
        raise RuntimeError("db down")

    pages.add("FROM lan_demos d LEFT JOIN lan_teams t", boom)
    response = client.get(f"/reports/{KEY}/")
    assert response.status_code == 200 and "Red Squad" in response.text
    assert "could not be read just now" in response.text
