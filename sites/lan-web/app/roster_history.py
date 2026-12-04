"""A player's roster history, shown beside them while they are being registered.

Past LAN teams come from ktp_lan. League stints come from ktpleague.gg's
internal route, never from its database, and a failed read degrades to a note
so registration never waits on the league.

The same route says whether the league has the player suspended. That is shown
to LAN staff only, as a flag: it blocks nothing here, and staff decide."""
from __future__ import annotations

import logging
import re
import threading
import time

import httpx

from . import db
from .config import settings
from .registration import STEAM_ID64_BASE, normalize_steam_id

log = logging.getLogger(__name__)

LEAGUE_TTL = 600
# After a failure, skip the league for a while so every page view does not pay the timeout.
FAILURE_BACKOFF = 60
TIMEOUT = 3.0
BATCH = 20

_lock = threading.Lock()
_cache: dict[str, tuple[float, dict]] = {}
_down_until = 0.0


def reset_cache() -> None:
    global _down_until
    with _lock:
        _cache.clear()
        _down_until = 0.0


def id64_of(raw) -> str | None:
    r = normalize_steam_id(raw)
    return r.steam_id64 if r.ok else None


def _stored_forms(id64: str) -> list[str]:
    """Every way a stored row may spell this account: rows predating the
    normaliser can carry STEAM_1 or the bare SteamID64."""
    account = int(id64) - STEAM_ID64_BASE
    y, z = account % 2, account // 2
    return [f"STEAM_0:{y}:{z}", f"STEAM_1:{y}:{z}", id64]


def _edition_key(edition: str) -> tuple[int, str]:
    m = re.search(r"(\d{4})$", edition or "")
    return (int(m.group(1)) if m else 0, edition or "")


def lan_history(id64s, current_edition: str) -> dict[str, list[dict]]:
    """Teams each player was on at earlier LANs, newest edition first."""
    out: dict[str, list[dict]] = {i: [] for i in id64s}
    forms = [f for i in out for f in _stored_forms(i)]
    if not forms:
        return out
    marks = ", ".join(["%s"] * len(forms))
    rows = db.query_all(
        "SELECT p.steam_id, p.edition, t.name AS team_name FROM lan_players p "
        "JOIN lan_teams t ON t.id = p.team_id AND t.edition = p.edition "
        f"WHERE p.edition <> %s AND p.steam_id IN ({marks})",
        (current_edition, *forms))
    for row in rows:
        key = id64_of(row["steam_id"])
        if key not in out:
            continue
        entry = {"edition": row["edition"], "team": row["team_name"]}
        if entry not in out[key]:
            out[key].append(entry)
    for entries in out.values():
        entries.sort(key=lambda e: _edition_key(e["edition"]), reverse=True)
    return out


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _clean_suspension(raw) -> dict | None:
    """The league's suspension flag, or None for unknown. A league build that
    predates the field, or any shape we did not ask for, is unknown: only an
    explicit `active: false` may read as not suspended. The league sends no
    reason and none is kept if one ever appears."""
    if not isinstance(raw, dict) or not isinstance(raw.get("active"), bool):
        return None
    if not raw["active"]:
        return {"active": False}
    if raw.get("record") not in ("current", "historical"):
        return None
    ends = raw.get("endsAt")
    if ends is not None:
        m = _DATE.match(ends) if isinstance(ends, str) else None
        if not m:
            return None
        ends = m.group(0)
    return {"active": True, "record": raw["record"], "ends_on": ends}


_PROFILE_PATH = re.compile(r"/player/[A-Za-z0-9._~%-]{1,128}")


def _clean_profile_path(raw) -> str | None:
    """The league's public profile path for this player, or None. Anything but a
    plain /player/<alias> is dropped: this ends up in an href on a public page."""
    return raw if isinstance(raw, str) and _PROFILE_PATH.fullmatch(raw) else None


def league_origin() -> str | None:
    """https://host of the league site, from the history route's own URL."""
    from urllib.parse import urlsplit
    parts = urlsplit(settings.league_history_url or "")
    return f"https://{parts.netloc}" if parts.scheme == "https" and parts.netloc else None


def profile_urls(team_ids, current_edition: str) -> dict[tuple, str]:
    """{(team id, alias): league profile URL} for the players on these teams
    whose SteamID was proven by a Steam sign-in and is one the league knows.

    A typed SteamID gets no link: the link says in public that two aliases are
    one person, and only a proven id supports that. Never raises; the link is a
    convenience on a page that has to render without it."""
    origin = league_origin()
    team_ids = [int(t) for t in team_ids]
    if not origin or not team_ids or not settings.league_history_secret:
        return {}
    try:
        marks = ", ".join(["%s"] * len(team_ids))
        rows = db.query_all(
            "SELECT team_id, display_name, steam_id FROM lan_players WHERE edition=%s "
            f"AND steam_verified_at IS NOT NULL AND steam_id IS NOT NULL AND team_id IN ({marks})",
            (current_edition, *team_ids)) or []
        ids = {(r["team_id"], r["display_name"]): id64_of(r["steam_id"]) for r in rows}
        league = league_history([i for i in ids.values() if i])
    except Exception as e:
        log.warning("league profile links unavailable: %s", type(e).__name__)
        return {}
    out = {}
    for key, id64 in ids.items():
        path = (league.get(id64) or {}).get("profile_path") if id64 else None
        if path:
            out[key] = origin + path
    return out


def suspended(league: dict | None) -> bool:
    """True only for a flag the league actually raised; unknown is not a yes."""
    s = (league or {}).get("suspension")
    return bool(s) and s["active"]


def _clean_player(p) -> tuple[str, dict] | None:
    """One answer from the route, or None if it is not the shape we asked for."""
    if not isinstance(p, dict) or not isinstance(p.get("steamId64"), str):
        return None
    if not isinstance(p.get("found"), bool) or not isinstance(p.get("history"), list):
        return None
    history = []
    for h in p["history"]:
        if not isinstance(h, dict):
            return None
        season, team, division = h.get("season"), h.get("team"), h.get("division")
        if not isinstance(season, int) or isinstance(season, bool) or not isinstance(team, str):
            return None
        history.append({"season": season, "team": team,
                        "division": division if isinstance(division, str) else None})
    return p["steamId64"], {"found": p["found"], "history": history,
                            "suspension": _clean_suspension(p.get("leagueSuspension")),
                            "profile_path": _clean_profile_path(p.get("profilePath"))}


def _fetch(id64s: list[str]) -> dict[str, dict]:
    r = httpx.get(settings.league_history_url,
                  params=[("steamId", i) for i in id64s],
                  headers={"x-internal-lan": settings.league_history_secret},
                  timeout=TIMEOUT, follow_redirects=False)
    r.raise_for_status()
    players = r.json().get("players")
    if not isinstance(players, list):
        raise ValueError("no players list")
    got = {}
    for p in players:
        cleaned = _clean_player(p)
        if cleaned is None:
            raise ValueError("unexpected player shape")
        got[cleaned[0]] = cleaned[1]
    if set(got) != set(id64s):
        raise ValueError("answer does not cover the ask")
    return got


def league_history(id64s) -> dict[str, dict | None]:
    """{found, history} per player, or None where the league could not be read."""
    global _down_until
    wanted = list(dict.fromkeys(id64s))
    out: dict[str, dict | None] = {i: None for i in wanted}
    if not wanted or not settings.league_history_url or not settings.league_history_secret:
        return out
    now = time.monotonic()
    with _lock:
        for i in wanted:
            hit = _cache.get(i)
            if hit and hit[0] > now:
                out[i] = hit[1]
        missing = [i for i in wanted if out[i] is None]
        if not missing or now < _down_until:
            return out
    for start in range(0, len(missing), BATCH):
        chunk = missing[start:start + BATCH]
        try:
            got = _fetch(chunk)
        except Exception as e:
            log.warning("league history unavailable: %s", type(e).__name__)
            with _lock:
                _down_until = time.monotonic() + FAILURE_BACKOFF
            break
        with _lock:
            for i, v in got.items():
                _cache[i] = (time.monotonic() + LEAGUE_TTL, v)
                out[i] = v
    return out


def for_roster(raw_ids, current_edition: str) -> dict:
    """History for every SteamID on a roster page, keyed by SteamID64.
    `league_unavailable` is set when any player's league half could not be read."""
    ids = list(dict.fromkeys(i for i in (id64_of(r) for r in raw_ids) if i))
    if not ids:
        return {"players": {}, "league_unavailable": False}
    lan = lan_history(ids, current_edition)
    league = league_history(ids)
    return {
        "players": {i: {"lan": lan.get(i, []), "league": league.get(i)} for i in ids},
        "league_unavailable": any(v is None for v in league.values()),
    }
