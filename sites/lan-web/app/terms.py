"""The registration terms and the edition record, as staff set them.

The terms (open or closed, close date, roster max, team cap, seats, fee) live
in lan_settings under terms:<edition>:<name>; the environment values are the
defaults for anything staff have not set. The edition record (name, dates,
venue, time zone, map pool, server count, roster lock) is one lan_editions row.

Read on every call, with no cache: closing registration has to take effect on
the next request."""
from __future__ import annotations

import datetime
import logging
import re
import zoneinfo
from dataclasses import dataclass

log = logging.getLogger(__name__)

TERM_NAMES = ("registration", "closes", "roster_max", "team_cap", "seats", "entry_fee")
NO_CLOSE = "none"
ROSTER_MAX_LIMIT = 30
TEAM_CAP_LIMIT = 64
SEATS_LIMIT = 2000
SERVER_LIMIT = 99
FEE_MAX = 60
NAME_MAX = 64
VENUE_MAX = 120
ADDRESS_MAX = 255
MAP_POOL_MAX = 40
_MAP = re.compile(r"[a-z0-9_]{1,48}")

EDITION_COLUMNS = ("name", "starts_on", "ends_on", "venue_name", "venue_address", "timezone",
                   "map_pool", "server_count", "rosters_lock_at")


def key(edition: str, name: str) -> str:
    return f"terms:{edition}:{name}"


@dataclass(frozen=True)
class Terms:
    registration_enabled: bool
    registration_closes: str
    roster_max: int
    team_cap: int | None
    seats: int
    entry_fee: str
    # False when lan_settings could not be read; registration then counts as closed.
    readable: bool = True
    staff_set: frozenset = frozenset()


def stored(edition: str) -> dict[str, str] | None:
    """What staff have set for this edition, or None if it could not be read."""
    from . import db
    keys = [key(edition, n) for n in TERM_NAMES]
    try:
        rows = db.query_all(
            f"SELECT s.k, s.v FROM lan_settings s WHERE s.k IN ({', '.join(['%s'] * len(keys))})",
            tuple(keys))
    except Exception as e:
        log.warning("registration terms unreadable: %s", type(e).__name__)
        return None
    prefix = key(edition, "")
    return {r["k"][len(prefix):]: r["v"] for r in rows or [] if (r["v"] or "") != ""}


def _int(raw, lo: int, hi: int):
    from .parse import bounded
    return bounded(raw, lo, hi)


def _env(s) -> dict:
    return dict(registration_enabled=bool(s.registration_enabled),
                registration_closes=s.registration_closes or "",
                roster_max=s.roster_max, team_cap=s.team_cap, seats=s.seats,
                entry_fee=s.entry_fee or "")


def of(s) -> Terms:
    """The terms in force for s.edition: staff values over the environment's."""
    return _layer(_env(s), stored(s.edition))


def env_defaults(s) -> Terms:
    """What applies where staff have set nothing."""
    return _layer(_env(s), {})


def _layer(env: dict, stored: dict | None) -> Terms:
    if stored is None:
        return Terms(**{**env, "registration_enabled": False}, readable=False)
    out, used = dict(env), set()
    if stored.get("registration") in ("0", "1"):
        out["registration_enabled"] = stored["registration"] == "1"
        used.add("registration")
    if "closes" in stored:
        out["registration_closes"] = "" if stored["closes"] == NO_CLOSE else stored["closes"]
        used.add("closes")
    n = _int(stored.get("roster_max"), 1, ROSTER_MAX_LIMIT)
    if n is not None:
        out["roster_max"] = n
        used.add("roster_max")
    n = _int(stored.get("team_cap"), 0, TEAM_CAP_LIMIT)
    if n is not None:
        out["team_cap"] = n or None
        used.add("team_cap")
    n = _int(stored.get("seats"), 1, SEATS_LIMIT)
    if n is not None:
        out["seats"] = n
        used.add("seats")
    if "entry_fee" in stored:
        out["entry_fee"] = stored["entry_fee"]
        used.add("entry_fee")
    return Terms(**out, staff_set=frozenset(used))


# ── the edition record ───────────────────────────────────────────────────
@dataclass(frozen=True)
class Edition:
    key: str
    name: str = ""
    starts_on: datetime.date | None = None
    ends_on: datetime.date | None = None
    venue_name: str = ""
    venue_address: str = ""
    timezone: str = ""
    map_pool: tuple = ()
    server_count: int | None = None
    # UTC. None means no date is set, not that rosters are open for ever.
    rosters_lock_at: datetime.datetime | None = None


def _date(v) -> datetime.date | None:
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    try:
        return datetime.date.fromisoformat(v) if v else None
    except (TypeError, ValueError):
        return None


def _utc(v) -> datetime.datetime | None:
    if isinstance(v, str):
        try:
            v = datetime.datetime.fromisoformat(v)
        except ValueError:
            return None
    if not isinstance(v, datetime.datetime):
        return None
    return v if v.tzinfo else v.replace(tzinfo=datetime.timezone.utc)


_warned = False


def edition_record(edition: str | None = None, strict: bool = False) -> Edition:
    """The record staff keep for an edition. Unset fields are empty; an
    unreadable table reads as nothing set, so pages fall back to the
    environment. strict is for a save, which must not log a guess as the old value."""
    global _warned
    from . import config, db
    edition = edition or config.edition()
    try:
        row = db.query_one(
            f"SELECT {', '.join(EDITION_COLUMNS)} FROM lan_editions WHERE edition=%s", (edition,))
    except Exception as e:
        if strict:
            raise
        if not _warned:
            log.warning("edition record unreadable: %s", type(e).__name__)
            _warned = True
        row = None
    if not row:
        return Edition(key=edition)
    return Edition(
        key=edition, name=row["name"] or "", starts_on=_date(row["starts_on"]),
        ends_on=_date(row["ends_on"]), venue_name=row["venue_name"] or "",
        venue_address=row["venue_address"] or "", timezone=row["timezone"] or "",
        map_pool=tuple(m for m in (row["map_pool"] or "").split(",") if m),
        server_count=row["server_count"], rosters_lock_at=_utc(row["rosters_lock_at"]))


# ── reading a staff form ─────────────────────────────────────────────────
def known_zone(name: str) -> bool:
    try:
        zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def local_to_utc(raw: str, tz: datetime.tzinfo) -> datetime.datetime | None:
    """'2027-06-01 23:59' on the venue's clock, as an aware UTC time."""
    try:
        dt = datetime.datetime.strptime(" ".join(raw.replace("T", " ").split()), "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return dt.replace(tzinfo=tz).astimezone(datetime.timezone.utc)


def parse_terms(form, tz: datetime.tzinfo) -> tuple[dict[str, str], list[str]]:
    """({name: value to store}, errors). An empty value clears the staff
    setting, so the environment default applies again."""
    out, errors = {}, []

    reg = (form.get("registration") or "").strip()
    if reg not in ("", "0", "1"):
        errors.append("Registration must be open, closed or the default.")
    out["registration"] = reg

    closes = " ".join((form.get("closes") or "").split())
    if closes and closes.lower() != NO_CLOSE:
        dt = local_to_utc(closes, tz)
        if dt is None:
            errors.append('The close date must look like 2027-06-01 23:59, or "none".')
        else:
            closes = dt.astimezone(tz).isoformat(timespec="minutes")
    out["closes"] = closes.lower() if closes.lower() == NO_CLOSE else closes

    for name, label, lo, hi in (("roster_max", "Roster max", 1, ROSTER_MAX_LIMIT),
                                ("team_cap", "Team cap", 0, TEAM_CAP_LIMIT),
                                ("seats", "Seats", 1, SEATS_LIMIT)):
        raw = (form.get(name) or "").strip()
        if raw and _int(raw, lo, hi) is None:
            errors.append(f"{label} must be a whole number from {lo} to {hi}.")
        out[name] = str(_int(raw, lo, hi)) if raw and _int(raw, lo, hi) is not None else ""

    fee = " ".join((form.get("entry_fee") or "").split())
    if len(fee) > FEE_MAX:
        errors.append(f"Keep the entry fee under {FEE_MAX} characters.")
    out["entry_fee"] = fee
    return out, errors


def parse_edition(form, default_tz: datetime.tzinfo) -> tuple[dict, list[str]]:
    """({column: value}, errors) for the edition record. Empty is stored as NULL."""
    out, errors = {}, []

    def text(name, limit):
        return " ".join((form.get(name) or "").split())[:limit] or None

    out["name"] = text("name", NAME_MAX)
    out["venue_name"] = text("venue_name", VENUE_MAX)
    out["venue_address"] = text("venue_address", ADDRESS_MAX)

    for name, label in (("starts_on", "start date"), ("ends_on", "end date")):
        raw = (form.get(name) or "").strip()
        out[name] = None
        if raw:
            try:
                out[name] = datetime.date.fromisoformat(raw)
            except ValueError:
                errors.append(f"The {label} must look like 2027-06-11.")
    if out["starts_on"] and out["ends_on"] and out["ends_on"] < out["starts_on"]:
        errors.append("The end date is before the start date.")

    zone = (form.get("timezone") or "").strip() or None
    if zone and not known_zone(zone):
        errors.append(f'"{zone[:64]}" is not a time zone name. Use one like America/Denver.')
        zone = None
    out["timezone"] = zone

    maps = [m for m in re.split(r"[\s,]+", (form.get("map_pool") or "").strip().lower()) if m]
    bad = [m for m in maps if not _MAP.fullmatch(m)]
    if bad:
        errors.append(f'"{bad[0][:48]}" is not a map name. Use names like dod_anzio.')
    if len(maps) > MAP_POOL_MAX:
        errors.append(f"A map pool holds at most {MAP_POOL_MAX} maps.")
    out["map_pool"] = ",".join(dict.fromkeys(maps)) or None

    raw = (form.get("server_count") or "").strip()
    out["server_count"] = _int(raw, 1, SERVER_LIMIT) if raw else None
    if raw and out["server_count"] is None:
        errors.append(f"The server count must be a whole number from 1 to {SERVER_LIMIT}.")

    raw = " ".join((form.get("rosters_lock_at") or "").split())
    out["rosters_lock_at"] = None
    if raw:
        tz = zoneinfo.ZoneInfo(zone) if zone else default_tz
        dt = local_to_utc(raw, tz)
        if dt is None:
            errors.append("The roster lock must look like 2027-06-01 23:59.")
        else:
            out["rosters_lock_at"] = dt.replace(tzinfo=None)
    return out, errors


def stored_edition_values(e: Edition) -> dict:
    """An Edition as parse_edition spells it, for comparing old against new."""
    return {"name": e.name or None, "starts_on": e.starts_on, "ends_on": e.ends_on,
            "venue_name": e.venue_name or None, "venue_address": e.venue_address or None,
            "timezone": e.timezone or None, "map_pool": ",".join(e.map_pool) or None,
            "server_count": e.server_count,
            "rosters_lock_at": e.rosters_lock_at.replace(tzinfo=None) if e.rosters_lock_at else None}
