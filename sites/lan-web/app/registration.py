"""Team registration for the current edition: the rules, the tokens, the reads.

Routes live in routes/registration_routes.py. Everything here reads
`settings.edition`, so a team, an invite or a player from another edition is
invisible rather than editable."""
from __future__ import annotations

import csv
import datetime
import hashlib
import io
import re
import secrets
from typing import NamedTuple

from . import config, db, terms as terms_mod
from .config import settings
from .paid import CONFIRMED
from .sheet import safe_cell

STEAM_ID64_BASE = 76561197960265728
STEAM_ID64_MAX = STEAM_ID64_BASE + 4294967295
# re.ASCII: Python's \d matches every Unicode digit, which int() then reads as a
# number nobody typed.
_LEGACY = re.compile(r"^STEAM_\d:([01]):(\d+)$", re.ASCII)
_ID64 = re.compile(r"^\d{17}$", re.ASCII)
_BARE_LEGACY = re.compile(r"^\d:[01]:\d+$", re.ASCII)

STEAM_ID_HELP = ("Enter your SteamID as STEAM_X:Y:Z (type status in the game console to see it), "
                 "or as a 17-digit SteamID64.")


class SteamId(NamedTuple):
    ok: bool
    steam_id64: str | None = None
    legacy: str | None = None
    reason: str | None = None


def normalize_steam_id(raw) -> SteamId:
    """Port of keep-the-prac's normalizeTypedSteamId.

    The universe digit is cosmetic (STEAM_0 and STEAM_1 are one account) and is
    canonicalised to 0; the Y digit is the account number's low bit and names a
    different person, so it is never touched."""
    s = (raw or "").strip()
    if not s:
        return SteamId(False, reason="empty")
    m = _LEGACY.match(s)
    if m:
        id64 = STEAM_ID64_BASE + int(m.group(2)) * 2 + int(m.group(1))
    elif _ID64.match(s):
        id64 = int(s)
    else:
        return SteamId(False, reason="unrecognised")
    if not STEAM_ID64_BASE <= id64 <= STEAM_ID64_MAX:
        return SteamId(False, reason="unrecognised")
    account = id64 - STEAM_ID64_BASE
    return SteamId(True, str(id64), f"STEAM_0:{account % 2}:{account // 2}")


def coerce_steam_id(raw) -> SteamId:
    """normalize_steam_id for staff-typed values: stray quotes and backticks
    stripped, and a bare 'X:Y:Z' read as STEAM_X:Y:Z."""
    s = (raw or "").strip().strip("`'\"").strip()
    if _BARE_LEGACY.match(s):
        s = "STEAM_" + s
    return normalize_steam_id(s)


def steam_key(raw) -> str:
    """One spelling per account: 'Y:Z'. The same key report_build.canonical_steam
    gives a STEAM_0 or STEAM_1 value, so the report roster and this map agree."""
    s = str(raw or "").strip()
    r = coerce_steam_id(s)
    if r.ok:
        return r.legacy[len("STEAM_0:"):]
    for prefix in ("STEAM_0:", "STEAM_1:"):
        if s.upper().startswith(prefix):
            return s[len(prefix):]
    return s


def steam_or_error(raw) -> tuple[str | None, str | None]:
    """(legacy id, None) or (None, the message to show)."""
    r = normalize_steam_id(raw)
    if r.ok:
        return r.legacy, None
    if r.reason == "empty":
        return None, "A SteamID is required. " + STEAM_ID_HELP
    return None, "That SteamID is not in a form we recognise. " + STEAM_ID_HELP


def terms() -> terms_mod.Terms:
    """The terms in force: what staff set, over the environment's defaults."""
    return terms_mod.of(settings)


def _starts_at(ed: terms_mod.Edition) -> datetime.datetime | None:
    if not ed.starts_on:
        return None
    from . import common
    tz = common.event_tz(ed.timezone or getattr(settings, "timezone", ""))
    return datetime.datetime.combine(ed.starts_on, datetime.time(), tz).astimezone(datetime.timezone.utc)


def event_starts_at() -> datetime.datetime | None:
    """Midnight of the edition's first day on the venue's clock; None with no start date."""
    return _starts_at(terms_mod.edition_record(settings.edition))


def event_started(now: datetime.datetime | None = None) -> bool:
    start = event_starts_at()
    return start is not None and (now or datetime.datetime.now(datetime.timezone.utc)) >= start


def _env_lock() -> datetime.datetime | None:
    raw = getattr(settings, "roster_lock_at", "")
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")) if raw else None
    except ValueError:
        dt = None
    # A bare time is ambiguous, so it sets nothing rather than a guessed zone.
    return dt if dt is not None and dt.tzinfo is not None else None


def rosters_lock_at() -> datetime.datetime | None:
    """When rosters lock: the edition record's time, else LAN_ROSTER_LOCK_AT, else
    the event's start. None while none of the three is known."""
    ed = terms_mod.edition_record(settings.edition)
    return ed.rosters_lock_at or _env_lock() or _starts_at(ed)


def rosters_locked(now: datetime.datetime | None = None) -> bool:
    """Whether the roster lock has passed. Unknown is not locked here: the
    registration close then stands in for it (roster_status)."""
    lock = rosters_lock_at()
    return lock is not None and (now or datetime.datetime.now(datetime.timezone.utc)) >= lock


# ── open / closed ────────────────────────────────────────────────────────
def closes_at(t: terms_mod.Terms | None = None) -> datetime.datetime | None:
    """The configured close, or None when unset. Raises ValueError when set but
    unreadable, or when it carries no offset (a bare time is ambiguous)."""
    raw = (t or terms()).registration_closes
    if not raw:
        return None
    dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("LAN_REGISTRATION_CLOSES needs a UTC offset")
    return dt


def status(now: datetime.datetime | None = None) -> dict:
    """Whether sign-ups and invite links work right now, and why not."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    t = terms()
    out = {"open": False, "reason": "", "closes_at": None, "bad_close": False, "late": False,
           "roster_max": t.roster_max, "team_cap": t.team_cap,
           "entry_fee": t.entry_fee, "edition": settings.edition,
           "edition_name": config.edition_name(settings),
           "seats": t.seats, "enabled": t.registration_enabled, "staff_set": t.staff_set,
           "readable": t.readable}
    if not t.readable:
        # Unreadable is closed, for the same reason an unreadable close date is.
        out["reason"] = "Registration is unavailable right now."
        return out
    try:
        out["closes_at"] = closes_at(t)
    except ValueError:
        # Unreadable is closed: an open-ended window nobody chose is the worse failure.
        out["bad_close"] = True
        out["reason"] = "Registration is closed."
        return out
    if not t.registration_enabled:
        # Switched off with teams already in is a registration that has ended.
        out["late"] = _any_team()
        out["reason"] = "Registration is closed." if out["late"] else "Registration is not open yet."
    elif out["closes_at"] is not None and now >= out["closes_at"]:
        out["reason"] = "Registration has closed."
    elif event_started(now):
        out["reason"] = "Registration closed when the event started."
    else:
        out["open"] = True
    return out


def is_open() -> bool:
    return status()["open"]


ROSTERS_LOCKED = "Rosters are locked."


def roster_status(now: datetime.datetime | None = None) -> dict:
    """Whether a captain may change a roster now: {open, reason}. Rosters stay
    open after registration closes, by date or by switch, until their own lock;
    with no lock known, registration's state stands in for it."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    st = status(now)
    if st["bad_close"] or not st["readable"]:
        return {"open": False, "reason": st["reason"]}
    lock = rosters_lock_at()
    if lock is None:
        return {"open": st["open"], "reason": st["reason"]}
    if now >= lock:
        return {"open": False, "reason": ROSTERS_LOCKED}
    return {"open": True, "reason": ""}


def roster_open() -> bool:
    return roster_status()["open"]


# ── invite tokens ────────────────────────────────────────────────────────
def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def new_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(24)
    return raw, hash_token(raw)


# ── reads ────────────────────────────────────────────────────────────────
def my_player(discord_id) -> dict | None:
    """The signed-in user's roster row in this edition, with its team."""
    return db.query_one(
        "SELECT p.id, p.team_id, p.display_name, p.steam_id, p.is_captain, p.is_sub, "
        "p.accepted_rules_at, t.name AS team_name, t.tag AS team_tag, t.registered_by, t.approved_at "
        "FROM lan_players p JOIN lan_teams t ON t.id = p.team_id "
        "WHERE p.discord_id=%s AND p.edition=%s",
        (int(discord_id), settings.edition))


def team(team_id) -> dict | None:
    return db.query_one(
        "SELECT id, name, tag, registered_by, registered_at, approved_at, approved_by, "
        "pending_name, pending_tag, pending_name_at "
        "FROM lan_teams WHERE id=%s AND edition=%s", (team_id, settings.edition))


def players(team_id) -> list[dict]:
    return db.query_all(
        "SELECT id, display_name, discord_id, discord_name, steam_id, steam_verified_at, "
        "is_captain, is_sub, invite_id FROM lan_players WHERE team_id=%s AND edition=%s "
        "ORDER BY is_captain DESC, is_sub, display_name", (team_id, settings.edition))


def pending_invites(team_id) -> list[dict]:
    return db.query_all(
        "SELECT id, label, steam_hint, is_sub, created_at, sent_at, send_count FROM lan_invites "
        "WHERE team_id=%s AND edition=%s AND accepted_at IS NULL AND revoked_at IS NULL "
        "ORDER BY id", (team_id, settings.edition))


def _any_team() -> bool:
    try:
        return team_count() > 0
    except Exception:
        return False  # the wording must not be why the page fails


def roster_used(team_id) -> int:
    """Seats taken: players plus invites still waiting. An invite holds its seat."""
    p = db.query_one("SELECT COUNT(*) AS n FROM lan_players WHERE team_id=%s AND edition=%s",
                     (team_id, settings.edition))
    i = db.query_one(
        "SELECT COUNT(*) AS n FROM lan_invites WHERE team_id=%s AND edition=%s "
        "AND accepted_at IS NULL AND revoked_at IS NULL", (team_id, settings.edition))
    return int(p["n"]) + int(i["n"])


def sent_back_sql(t: str = "t") -> str:
    """True for a registration staff sent back or refused and have not approved
    since: it holds no place under the cap until they do."""
    return (f"({t}.registered_by IS NOT NULL AND {t}.approved_at IS NULL AND EXISTS ("
            "SELECT 1 FROM lan_admin_audit a WHERE a.action IN ('team_unapprove','team_refuse') "
            f"AND a.target=CONCAT('team:', {t}.id)))")


# Every place count reads this, so the cap, /teams, /registration and staff agree.
PLACES_SQL = f"SELECT COUNT(*) AS n FROM lan_teams t WHERE t.edition=%s AND NOT {sent_back_sql()}"


def team_count() -> int:
    """Places taken under the cap: every team in this edition but the sent-back ones."""
    r = db.query_one(PLACES_SQL, (settings.edition,))
    return int(r["n"])


def field_full() -> bool:
    cap = terms().team_cap
    return bool(cap) and team_count() >= cap


# Counted inside the INSERT ... SELECT that adds a seat, after the team row is
# locked, so two requests at the limit cannot both pass.
ROSTER_HAS_ROOM = (
    "(SELECT COUNT(*) FROM lan_players WHERE team_id=%s AND edition=%s) + "
    "(SELECT COUNT(*) FROM lan_invites WHERE team_id=%s AND edition=%s "
    "AND accepted_at IS NULL AND revoked_at IS NULL) < %s")


def roster_room_params(team_id) -> tuple:
    e = settings.edition
    return (team_id, e, team_id, e, terms().roster_max)


def team_row_lock(team_id):
    """Serialises every seat change on one team until the transaction ends."""
    return ("SELECT id FROM lan_teams WHERE id=%s AND edition=%s FOR UPDATE",
            (team_id, settings.edition))


def team_cap_reached() -> bool:
    return field_full()


def team_cap_lock() -> list:
    """Locks this edition's team range, so the cap count below cannot be raced.
    Nothing to lock when there is no cap."""
    if not terms().team_cap:
        return []
    return [("SELECT id FROM lan_teams WHERE edition=%s FOR UPDATE", (settings.edition,))]


def team_insert_within_cap(name, tag, registered_by):
    """The team INSERT, as a no-op once the cap is reached."""
    cap = terms().team_cap
    if not cap:
        return ("INSERT INTO lan_teams (edition, name, tag, registered_by, registered_at) "
                "VALUES (%s, %s, %s, %s, NOW())", (settings.edition, name, tag, registered_by))
    return ("INSERT INTO lan_teams (edition, name, tag, registered_by, registered_at) "
            "SELECT %s, %s, %s, %s, NOW() FROM (SELECT 1) AS one "
            f"WHERE ({PLACES_SQL}) < %s",
            (settings.edition, name, tag, registered_by, settings.edition, cap))


def approve_within_cap(team_id, approver):
    """The approval UPDATE, as a no-op when the team was sent back and the field
    has no place left; a waiting team already holds its place. Run it after
    team_cap_lock(): whether the team was sent back is read here, under the lock."""
    cap = terms().team_cap
    if not cap:
        return ("UPDATE lan_teams SET approved_at=NOW(), approved_by=%s WHERE id=%s AND edition=%s",
                (int(approver), team_id, settings.edition))
    # The derived table is materialised first, which MySQL needs to read the table it updates.
    return ("UPDATE lan_teams SET approved_at=NOW(), approved_by=%s WHERE id=%s AND edition=%s "
            f"AND (NOT {sent_back_sql('lan_teams')} "
            f"OR (SELECT n FROM ({PLACES_SQL}) AS places) < %s)",
            (int(approver), team_id, settings.edition, settings.edition, cap))


def is_sent_back(team_id) -> bool:
    return db.query_one(
        f"SELECT t.id FROM lan_teams t WHERE t.id=%s AND t.edition=%s AND {sent_back_sql()}",
        (team_id, settings.edition)) is not None


def refusals(team_ids) -> dict[int, str]:
    """{team id: staff's reason} for each of these unapproved teams whose newest
    decision is a refusal. Pass only teams that are not approved."""
    ids = [int(i) for i in team_ids]
    if not ids:
        return {}
    out = {}
    for r in db.query_all(
            "SELECT target, action, new_value FROM lan_admin_audit "
            "WHERE action IN ('team_refuse','team_unapprove') "
            f"AND target IN ({','.join(['%s'] * len(ids))}) ORDER BY id",
            tuple(f"team:{i}" for i in ids)):
        tid = int(r["target"].split(":", 1)[1])
        out.pop(tid, None)
        if r["action"] == "team_refuse":
            out[tid] = (r["new_value"] or "").removeprefix("refused: ")
    return out


def mark_refused(teams: list[dict]) -> list[dict]:
    """Set t["refused"]: staff's reason for a refused registration, None for any other team."""
    why = refusals([t["id"] for t in teams if t.get("registered_by") and not t.get("approved_at")])
    for t in teams:
        t["refused"] = why.get(t["id"])
    return teams


def seats() -> dict:
    """Confirmed players against the venue's seats. A waiting invite holds a roster
    spot but not a seat: nobody has said yes yet."""
    r = db.query_one(
        "SELECT COUNT(*) AS n FROM lan_players p LEFT JOIN lan_invites i ON i.id = p.invite_id "
        f"WHERE p.edition=%s AND {CONFIRMED}", (settings.edition,))
    taken = int(r["n"]) if r else 0
    total = terms().seats
    return {"taken": taken, "total": total, "full": taken >= total}


def accept_rules(player_id) -> None:
    """Stamp a player's acknowledgement once; a second click keeps the first time."""
    db.execute("UPDATE lan_players SET accepted_rules_at=NOW() "
               "WHERE id=%s AND edition=%s AND accepted_rules_at IS NULL",
               (player_id, settings.edition))


def steam_owner(key: str, exclude: int | None = None) -> str | None:
    """Who already answers to this SteamID key in the current edition, as words,
    or None. Compared by key, so STEAM_0, STEAM_1 and a SteamID64 all collide."""
    for p in db.query_all("SELECT id, display_name, steam_id FROM lan_players WHERE edition=%s",
                          (settings.edition,)):
        if p["id"] != exclude and (p["steam_id"] or "").strip() and steam_key(p["steam_id"]) == key:
            return f"{p['display_name']}'s registered SteamID"
    for a in db.query_all(
            "SELECT a.player_id, p.display_name, a.steam_id FROM lan_player_aliases a "
            "JOIN lan_players p ON p.id = a.player_id WHERE a.edition=%s AND a.revoked_at IS NULL",
            (settings.edition,)):
        if steam_key(a["steam_id"]) == key:
            return f"an alternate for {a['display_name']}"
    return None


def steam_taken(legacy: str) -> bool:
    """A live alternate counts: registering it as a primary would take the
    matches played on it away from the player it was lent to."""
    return steam_owner(steam_key(legacy)) is not None


def staff_row_for(team_id, legacy: str) -> dict | None:
    """A row staff added to this team with this SteamID and nobody signed in on it:
    the seat an invited player with that Steam account takes over."""
    key = steam_key(legacy)
    for p in db.query_all(
            "SELECT id, steam_id FROM lan_players WHERE team_id=%s AND edition=%s "
            "AND discord_id IS NULL AND invite_id IS NULL", (team_id, settings.edition)):
        if (p["steam_id"] or "").strip() and steam_key(p["steam_id"]) == key:
            return p
    return None


def invite_by_token(raw: str) -> dict | None:
    """The invite a link names, with its team, in this edition only."""
    if not raw or len(raw) > 128:
        return None
    return db.query_one(
        "SELECT i.id, i.team_id, i.label, i.steam_hint, i.is_sub, i.accepted_at, i.revoked_at, "
        "t.name AS team_name, t.tag AS team_tag "
        "FROM lan_invites i JOIN lan_teams t ON t.id = i.team_id "
        "WHERE i.token_hash=%s AND i.edition=%s",
        (hash_token(raw), settings.edition))


PUBLIC_TEAMS = ("edition=%s AND (registered_by IS NULL OR approved_at IS NOT NULL)")


def public_teams() -> list[dict]:
    """Teams the public may see: staff-added ones, and approved registrations."""
    rows = db.query_all(
        f"SELECT id, name, tag, seed FROM lan_teams WHERE {PUBLIC_TEAMS} "
        "ORDER BY COALESCE(seed, 999), name", (settings.edition,))
    for t in rows:
        t["players"] = db.query_all(
            "SELECT display_name, is_captain, is_sub FROM lan_players "
            "WHERE team_id=%s AND edition=%s ORDER BY is_captain DESC, is_sub, display_name",
            (t["id"], settings.edition))
        t["short"] = short_of(len(t["players"]))
    return rows


def waiting_teams() -> list[dict]:
    """Registrations staff have not approved yet, for /teams: name, tag and player
    count only, no roster. A team staff sent back stays off it until re-approved;
    a withdrawn team is deleted, so it is never here."""
    rows = db.query_all(
        "SELECT t.id, t.name, t.tag, (SELECT COUNT(*) FROM lan_players p "
        "WHERE p.team_id = t.id AND p.edition = t.edition) AS players "
        "FROM lan_teams t WHERE t.edition=%s AND t.registered_by IS NOT NULL "
        f"AND t.approved_at IS NULL AND NOT {sent_back_sql()} ORDER BY t.id", (settings.edition,))
    return [{"name": r["name"], "tag": r["tag"], "players": int(r["players"])} for r in rows]


def min_roster() -> int:
    return getattr(settings, "min_roster", 6)


def short_of(players: int) -> dict | None:
    """{have, need} for a roster below the seeding minimum, else None."""
    need = min_roster()
    return {"have": players, "need": need} if need and players < need else None


def shown_name(name, tag) -> str:
    return f"{name} [{tag}]" if tag else name


def rename_taken(team_id, name) -> bool:
    """Another team in this edition already has the name, or is waiting for it."""
    return db.query_one(
        "SELECT id FROM lan_teams WHERE edition=%s AND id<>%s AND (name=%s OR pending_name=%s)",
        (settings.edition, team_id, name, name)) is not None


def pending_count() -> int:
    """Waiting teams that hold a place: the sent-back ones are not counted."""
    r = db.query_one(
        "SELECT COUNT(*) AS n FROM lan_teams t WHERE t.edition=%s "
        f"AND t.registered_by IS NOT NULL AND t.approved_at IS NULL AND NOT {sent_back_sql()}",
        (settings.edition,))
    return int(r["n"])


def admin_teams() -> list[dict]:
    rows = db.query_all(
        "SELECT id, name, tag, registered_by, registered_at, approved_at, approved_by, "
        f"pending_name, pending_tag, pending_name_at, {sent_back_sql('lan_teams')} AS sent_back "
        "FROM lan_teams WHERE edition=%s ORDER BY approved_at IS NOT NULL, registered_at, name",
        (settings.edition,))
    for t in rows:
        t["players"] = players(t["id"])
        t["invites"] = pending_invites(t["id"])
    return mark_refused(rows)


# ── export ───────────────────────────────────────────────────────────────
EXPORT_HEADER = ["edition", "team", "tag", "team_status", "role", "status", "alias",
                 "discord_name", "discord_id", "steam_id", "steam_verified_at",
                 "rules_accepted_at", "checked_in_at", "team_registered_at", "team_approved_at",
                 "team_approved_by", "paid_marked_by", "paid", "paid_at"]


def export_marks() -> dict:
    """Per player id, the timestamps the roster read leaves out: rules accepted, checked in."""
    rows = db.query_all("SELECT id, accepted_rules_at, checked_in_at FROM lan_players "
                        "WHERE edition=%s", (settings.edition,)) or []
    return {r["id"]: r for r in rows}


def export_csv(teams: list[dict], marks: dict | None = None) -> str:
    """Expects paid.annotate to have run on `teams`; paid is blank for anyone not yet confirmed."""
    marks = marks or {}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(EXPORT_HEADER)
    for t in teams:
        tstat = ("approved" if (t["approved_at"] or not t["registered_by"]) else
                 "pending" if t.get("refused") is None else "refused")
        base = [settings.edition, t["name"], t["tag"], tstat]
        team_times = [t.get("registered_at"), t.get("approved_at"), t.get("approved_by")]
        for p in t["players"]:
            role = "captain" if p["is_captain"] else ("sub" if p["is_sub"] else "player")
            confirmed = p.get("confirmed")
            paid = ("yes" if p.get("paid_at") else "no") if confirmed else None
            m = marks.get(p["id"]) or {}
            w.writerow([safe_cell(v) for v in base + [role, "confirmed", p["display_name"],
                        p["discord_name"], p["discord_id"], p["steam_id"], p.get("steam_verified_at"),
                        m.get("accepted_rules_at"), m.get("checked_in_at")] + team_times + [
                        p.get("paid_by") if confirmed else None, paid,
                        p.get("paid_at") if confirmed else None]])
        for i in t["invites"]:
            w.writerow([safe_cell(v) for v in base + ["sub" if i["is_sub"] else "player", "invited",
                        i["label"], None, None, i["steam_hint"], None, None, None] + team_times + [
                        None, None, None]])
    return buf.getvalue()
