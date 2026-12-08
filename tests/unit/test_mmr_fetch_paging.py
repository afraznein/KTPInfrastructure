"""The weekly MMR reads page through PostgREST instead of stopping at row 1000.

One request with `limit=1000` cut S10's game_match_player read at 1000 of
1543 rows, so every fixture after 2026-11-01 lost its participants and the
ladder stayed at 76 bound fixtures for five weeks with no error anywhere.

Pure logic with a fake PostgREST, no network and no openskill.
"""
import ast
import io
import json
import sys
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

MMR = Path(__file__).resolve().parents[2] / "scripts" / "mmr"
sys.path.insert(0, str(MMR))

import website_rest as WR  # noqa: E402


class FakeResponse:
    def __init__(self, body, content_range):
        self._body = body
        self.headers = {"Content-Range": content_range}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakePostgrest:
    """Serves `rows` sorted by id, honouring limit/offset and a server-side max_rows."""

    def __init__(self, n, max_rows=None, fail_at_offset=None):
        self.rows = [{"id": i, "game_match_id": i // 12} for i in range(n, 0, -1)]
        self.max_rows = max_rows
        self.fail_at_offset = fail_at_offset
        self.requests = []

    def __call__(self, req, timeout):
        q = {k: v[0] for k, v in parse_qs(urlsplit(req.full_url).query).items()}
        self.requests.append((q, dict(req.header_items())))
        offset, limit = int(q["offset"]), int(q["limit"])
        if offset == self.fail_at_offset:
            raise urllib.error.HTTPError(req.full_url, 500, "boom", {},
                                         io.BytesIO(b'{"code":"57014"}'))
        if self.max_rows:
            limit = min(limit, self.max_rows)
        ordered = sorted(self.rows, key=lambda r: r["id"])
        page = ordered[offset:offset + limit]
        total = len(ordered)
        rng = f"{offset}-{offset + len(page) - 1}/{total}" if page else f"*/{total}"
        return FakeResponse(json.dumps(page).encode(), rng)


def read(server, **kw):
    return WR.fetch("key", "game_match_player", "id,game_match_id", "&game_match_id=in.(1,2)",
                    order="id", opener=server, log=lambda *_: None, **kw)


def test_reads_every_row_across_pages_in_order():
    server = FakePostgrest(2500)
    rows = read(server)
    assert [r["id"] for r in rows] == list(range(1, 2501))
    assert [q["offset"] for q, _ in server.requests] == ["0", "1000", "2000"]
    assert all(q["limit"] == "1000" and q["order"] == "id" for q, _ in server.requests)
    assert all(q["game_match_id"] == "in.(1,2)" for q, _ in server.requests)


def test_an_exactly_full_last_page_still_reads_one_more_and_stops():
    server = FakePostgrest(2000)
    assert len(read(server)) == 2000
    assert len(server.requests) == 3


def test_an_empty_table_is_empty_not_an_error():
    assert read(FakePostgrest(0)) == []


def test_a_failed_page_fails_the_read_rather_than_returning_what_it_has():
    with pytest.raises(RuntimeError, match="HTTP 500 at offset 1000"):
        read(FakePostgrest(2500, fail_at_offset=1000))


def test_a_server_cap_below_the_page_size_is_caught_by_the_count():
    # max-rows 500 makes the first page look short; only the count notices.
    with pytest.raises(RuntimeError, match="collected 500 rows but PostgREST counted 2500"):
        read(FakePostgrest(2500, max_rows=500))


def test_a_missing_count_is_an_error():
    def no_count(req, timeout):
        return FakeResponse(b"[]", None)
    with pytest.raises(RuntimeError, match="no row count"):
        read(no_count)


def test_only_the_first_page_asks_for_the_count():
    server = FakePostgrest(1500)
    read(server)
    prefers = [h.get("Prefer") for _, h in server.requests]
    assert prefers == ["count=exact", None]


@pytest.mark.parametrize("order", ["", "started_at", "game_match_id", "id,started_at"])
def test_an_order_that_does_not_end_in_the_key_is_refused(order):
    with pytest.raises(ValueError):
        WR.fetch("key", "game_match", "id", order=order, opener=FakePostgrest(1))


@pytest.mark.parametrize("extra", ["&order=id", "&limit=5", "&offset=3"])
def test_paging_params_cannot_be_smuggled_in_through_extra(extra):
    with pytest.raises(ValueError):
        WR.fetch("key", "game_match", "id", extra, order="id", opener=FakePostgrest(1))


def test_the_row_count_is_logged():
    lines = []
    WR.fetch("key", "player", "id", order="id", opener=FakePostgrest(1200), log=lines.append)
    assert lines == ["  fetched player: 1200 rows"]


def _fetch_calls():
    """Every call to the weekly fetch across scripts/mmr, by file."""
    for path in sorted(MMR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            direct = path.name == "run_weekly.py" and isinstance(f, ast.Name) and f.id == "fetch"
            via = (isinstance(f, ast.Attribute) and f.attr == "fetch"
                   and isinstance(f.value, ast.Name) and f.value.id in ("W", "RW", "WR"))
            if direct or via:
                yield path.name, node


def test_every_caller_passes_an_order_that_ends_in_the_key():
    calls = list(_fetch_calls())
    assert len(calls) >= 10
    for name, node in calls:
        order = next((k.value for k in node.keywords if k.arg == "order"), None)
        assert isinstance(order, ast.Constant), f"{name}:{node.lineno} has no literal order"
        assert order.value.split(",")[-1] == "id", f"{name}:{node.lineno} order {order.value!r}"


def test_the_weekly_run_reads_through_the_pager():
    pytest.importorskip("openskill")
    import run_weekly as RW
    assert RW.fetch is WR.fetch
