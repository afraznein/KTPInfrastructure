"""Which captains the DM bot can reach, for the staff page.

A captain DM only lands when the bot shares a guild with the captain, and
notify.py swallows the failure. This asks Discord read-only (no DM is opened
or sent), caches the answer briefly, and reports anything it could not
establish as "unknown" rather than raising."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from . import config, db, parse
from .notify import _API, _UA

TTL = 300
MIN_REFRESH = 60
# Captains are checked one after another; past this the rest read unknown
# rather than holding the page open while Discord times out.
DEADLINE = 15

REACHABLE, UNREACHABLE, UNKNOWN, NO_ID = "reachable", "unreachable", "unknown", "no_id"

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "rows": None, "blocked_until": 0.0}


class RateLimited(Exception):
    def __init__(self, retry_after: float):
        super().__init__(retry_after)
        self.retry_after = retry_after


def _get(path: str, token: str):
    """GET a Discord API path. Returns the decoded body, or None on 404."""
    req = urllib.request.Request(
        _API + path,
        headers={"Authorization": f"Bot {token}", "User-Agent": _UA},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        if e.code == 429:
            try:
                wait = float(json.loads(e.read().decode()).get("retry_after", 5))
            except Exception:
                wait = 5.0
            raise RateLimited(wait) from e
        raise


def _captains() -> list[dict]:
    return db.query_all(
        "SELECT p.display_name, p.discord_id, t.name AS team "
        "FROM lan_players p JOIN lan_teams t ON t.id = p.team_id "
        "WHERE p.is_captain = 1 AND p.edition = %s ORDER BY t.name",
        (config.settings.edition,),
    )


def _status(uid: str, guilds: list[str], token: str) -> str:
    errored = False
    for gid in guilds:
        try:
            if _get(f"/guilds/{gid}/members/{uid}", token) is not None:
                return REACHABLE
        except RateLimited:
            raise
        except Exception:
            errored = True
    return UNKNOWN if errored else UNREACHABLE


def _run(captains: list[dict], token: str, now: float) -> list[dict]:
    rows = [dict(c) for c in captains]
    pending = []
    for r in rows:
        uid = str(r.get("discord_id") or "").strip()
        if not parse.is_snowflake(uid):
            r["status"] = NO_ID
        else:
            r["status"] = UNKNOWN
            pending.append((r, uid))
    if not pending or now < _cache["blocked_until"]:
        return rows
    try:
        guilds = [str(g["id"]) for g in (_get("/users/@me/guilds", token) or [])]
    except RateLimited as e:
        _cache["blocked_until"] = now + e.retry_after
        return rows
    except Exception:
        return rows
    start = time.monotonic()
    for r, uid in pending:
        if time.monotonic() - start > DEADLINE:
            break
        try:
            r["status"] = _status(uid, guilds, token)
        except RateLimited as e:
            _cache["blocked_until"] = now + e.retry_after
            break
    return rows


def report(force: bool = False, now: float | None = None) -> dict:
    """Captain rows with a status each. Never raises; a failed roster read or
    Discord call leaves rows unknown. force refreshes, but not more often than
    MIN_REFRESH, so a staff member mashing the button cannot hammer Discord."""
    now = time.time() if now is None else now
    token = config.settings.discord_bot_token
    if not token:
        return {"configured": False, "rows": [], "checked_at": None}
    with _lock:
        age = now - _cache["at"]
        stale = _cache["rows"] is None or age >= TTL or (force and age >= MIN_REFRESH)
        if stale:
            try:
                captains = _captains()
            except Exception:
                captains = None
            if captains is None:
                return {"configured": True, "rows": None, "checked_at": None}
            _cache["rows"] = _run(captains, token, now)
            _cache["at"] = now
        return {"configured": True, "rows": _cache["rows"], "checked_at": _cache["at"]}


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, rows=None, blocked_until=0.0)
