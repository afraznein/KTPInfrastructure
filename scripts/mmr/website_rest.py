"""Paged, read-only PostgREST reads of the ktp schema.

PostgREST answers at most one page per request, so a single request with
`limit=1000` silently drops everything past row 1000. That is what froze the
weekly ladder at 76 bound fixtures once S10 passed 1000 game_match_player rows.

So every read here pages until a short page, under a caller-supplied order
that must end in the primary key (offset paging over a non-unique order can
skip or repeat rows between pages), and checks the total it collected against
the count PostgREST reports. Any failed page fails the whole read; there is no
partial result.

No third-party imports, so the tests run without openskill.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

PROJECT_URL = "https://yxpjfenpnwksvvquqlde.supabase.co"
PAGE_SIZE = 1000
UNIQUE_TAIL = "id"


def _check_order(table: str, order: str, extra: str) -> None:
    if not order:
        raise ValueError(f"{table}: fetch needs an explicit order")
    last = order.split(",")[-1].strip().split(".")[0]
    if last != UNIQUE_TAIL:
        raise ValueError(f"{table}: order {order!r} must end in {UNIQUE_TAIL!r} "
                         "so pages cannot skip or repeat rows")
    for param in ("order=", "limit=", "offset="):
        if f"&{param}" in extra:
            raise ValueError(f"{table}: pass ordering and paging through fetch, not extra ({param})")


def _total(table: str, content_range: str | None) -> int:
    # "0-999/1543", or "*/0" for an empty result.
    try:
        return int((content_range or "").rsplit("/", 1)[1])
    except (IndexError, ValueError):
        raise RuntimeError(f"{table}: no row count in Content-Range {content_range!r}") from None


def fetch(key: str, table: str, select: str, extra: str = "", *, order: str,
          page_size: int = PAGE_SIZE, opener=urllib.request.urlopen, log=print) -> list[dict]:
    _check_order(table, order, extra)
    rows: list[dict] = []
    expected = None
    offset = 0
    while True:
        url = (f"{PROJECT_URL}/rest/v1/{table}?select={select}{extra}"
               f"&order={order}&limit={page_size}&offset={offset}")
        headers = {"apikey": key, "Authorization": f"Bearer {key}", "Accept-Profile": "ktp"}
        if expected is None:
            headers["Prefer"] = "count=exact"
        req = urllib.request.Request(url, headers=headers)
        try:
            with opener(req, timeout=30) as resp:
                page = json.loads(resp.read())
                if expected is None:
                    expected = _total(table, resp.headers.get("Content-Range"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{table}: HTTP {e.code} at offset {offset} -- "
                               f"{e.read().decode('utf-8', 'replace')[:300]}") from e
        if not isinstance(page, list):
            raise RuntimeError(f"{table}: expected a JSON array at offset {offset}")
        rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size
    if len(rows) != expected:
        # A server-side max-rows below page_size, or rows written mid-read.
        raise RuntimeError(f"{table}: collected {len(rows)} rows but PostgREST counted {expected}")
    log(f"  fetched {table}: {len(rows)} rows")
    return rows
