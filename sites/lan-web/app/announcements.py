"""The dated announcements list: fee, close-date and rule-change news that has
to stay readable after the one-line banner is cleared."""
from __future__ import annotations

import datetime

from . import common, db
from .config import edition

TITLE_MAX = 120
BODY_MAX = 2000
LIST_MAX = 50


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def local_stamp(stamp) -> str:
    """'12 Jun 2027, 6:42 PM MDT': a stored UTC time on the venue's clock."""
    if isinstance(stamp, str):
        stamp = datetime.datetime.fromisoformat(stamp)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=datetime.timezone.utc)
    local = stamp.astimezone(common.event_tz())
    day = local.strftime("%d %b %Y").lstrip("0")
    clock = local.strftime("%I:%M %p").lstrip("0")
    return f"{day}, {clock} {local.tzname() or ''}".strip()


def clean(title, body) -> tuple[str, str, str | None]:
    """(title, body, why not). The title is one line; the body keeps its line
    breaks and nothing else — it is shown as text, never as markup."""
    title = common.clean_text(title, TITLE_MAX)
    lines = [" ".join(ln.split()) for ln in (body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    body = "\n".join(lines).strip()
    if not title:
        return title, body, "An announcement needs a title."
    if not body:
        return title, body, "An announcement needs some text."
    if len(body) > BODY_MAX:
        return title, body, f"Keep the text under {BODY_MAX} characters."
    return title, body, None


def recent() -> list[dict]:
    """This edition's posts, newest first, each with its venue-clock stamps."""
    rows = db.query_all(
        "SELECT id, title, body, posted_at, edited_at FROM lan_announcements "
        "WHERE edition=%s ORDER BY posted_at DESC, id DESC LIMIT %s",
        (edition(), LIST_MAX))
    for r in rows:
        r["posted_local"] = local_stamp(r["posted_at"])
        r["edited_local"] = local_stamp(r["edited_at"]) if r["edited_at"] else ""
    return rows


def get(post_id: int) -> dict | None:
    return db.query_one(
        "SELECT id, title, body FROM lan_announcements WHERE id=%s AND edition=%s",
        (post_id, edition()))


def as_logged(title: str, body: str) -> str:
    return f"{title}\n{body}"
