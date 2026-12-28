"""LAN-day check-in. Players self-check-in via Discord login; captains confirm
the team; staff check in, or take off, a player who cannot do it themselves.
Public board shows who's present.

Closed until staff open it, per edition, so nobody can check in before the
event. A player's first check-in stands: a second press never moves the time.
Staff can still clear the board via checkin_reset."""
import csv
import datetime
import io
from datetime import date

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from .. import admin_audit, auth, checkin, common, db, event_field, parse, seeding
from ..config import edition
from ..sheet import safe_cell
from ..templating import templates

router = APIRouter()

CLOSED = ("Check-in is not open yet. Staff open it when the event starts — "
          "nothing was recorded.")
AWAITING_APPROVAL = ("Your team is still awaiting staff approval, so it cannot check in yet — "
                     "nothing was recorded. Ask staff at the desk.")


def open_key(ed: str | None = None) -> str:
    """Per edition, so a new event never inherits the last one's open desk."""
    return f"checkin_open:{ed or edition()}"


def is_open() -> bool:
    """Only an explicit staff "1" opens it: unset, or anything else, is closed."""
    return seeding.get_setting(open_key(), "0") == "1"


def draft_key(ed: str | None = None) -> str:
    """Per edition, like the desk: a Friday draft is one event's format, not the site's."""
    return f"draft_pool:{ed or edition()}"


def draft_pool_on() -> bool:
    """Off unless staff turn it on for this edition; 2026's draft is not a given for the next."""
    return seeding.get_setting(draft_key(), "0") == "1"


def require_open() -> None:
    if not is_open():
        raise HTTPException(status_code=409, detail=CLOSED)


def _utc_now() -> str:
    # Written from here, not NOW(): the receipt converts to the venue zone, so
    # the stored time must not depend on the database session's zone.
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def receipt_time(stamp) -> str:
    """'6:42 PM MDT on 12 Jun': a stored check-in time on the venue's clock."""
    if isinstance(stamp, str):
        stamp = datetime.datetime.fromisoformat(stamp)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=datetime.timezone.utc)
    local = stamp.astimezone(common.event_tz())
    clock = local.strftime("%I:%M %p").lstrip("0")
    return f"{clock} {local.tzname() or ''}".strip() + local.strftime(" on %d %b").replace(" 0", " ")


# Columns B:H of the draft sheet's Pool tab, in order. The sheet keeps its formula
# columns out at J:K so this block pastes contiguously at B4 without clobbering them.
POOL_COLUMNS = ["PLAYER", "HERE", "STATUS", "ROLE", "STEAM ID", "WEAPONS", "SRC"]


def _checked_in() -> list[dict]:
    """Checked-in players, sorted on the real name, so the formula guard can't reorder anyone.

    Read in its own connection from the board's, so a check-in landing mid-render
    can leave this one name ahead: harmless at LAN scale."""
    rows = db.query_all(
        "SELECT display_name, steam_id, is_captain, team_id FROM lan_players "
        "WHERE checked_in_at IS NOT NULL AND edition=%s AND team_id IN ("
        "SELECT id FROM lan_teams WHERE edition=%s AND (registered_by IS NULL OR approved_at IS NOT NULL))",
        (edition(), edition())
    )
    clean = [r for r in rows if (r["display_name"] or "").strip()]
    clean.sort(key=lambda r: r["display_name"].strip().casefold())
    return clean


def _pool_row(r: dict) -> list[str]:
    return [
        safe_cell(r["display_name"].strip()),
        "TRUE",
        "IN",
        "CAPTAIN" if r["is_captain"] else "PLAYER",
        safe_cell((r["steam_id"] or "").strip()),
        "",
        "SITE",
    ]


def _draft_pool() -> list[list[str]]:
    """Checked-in players as Pool-tab rows: the Friday draft pool.

    Team-agnostic on purpose: Friday drafts players, so the roster they arrived
    on is noise on the clipboard block. The CSV adds it as a last column.

    WEAPONS is blank: lan_players has no such column. It ships anyway to keep the
    block aligned with the sheet: drop it and every later column lands one left."""
    return [_pool_row(r) for r in _checked_in()]


@router.get("/checkin", name="checkin")
def checkin_page(request: Request):
    ctx = common.base_ctx(request, "checkin")
    # Check-in can open before the draw, at the door; until then the board is empty.
    if not is_open():
        held = common.held_page(request, ctx, "Check-in", "Check-in",
                                note="Staff open check-in when the event starts. The board appears here then.")
        if held:
            return held
    cond, params = event_field.where()
    teams = db.query_all(f"SELECT id, name, tag, checked_in_at, registered_by, approved_at FROM lan_teams "
                         f"WHERE {cond} ORDER BY name",
                         params)
    for t in teams:
        roster = db.query_all(
            "SELECT id, display_name, is_captain, is_sub, checked_in_at FROM lan_players "
            "WHERE team_id=%s ORDER BY is_captain DESC, display_name",
            (t["id"],),
        )
        t["waiting"] = bool(t.get("registered_by")) and not t.get("approved_at")
        t["roster"] = roster
        t["checked_in"] = [p for p in roster if p["checked_in_at"]]
        t["present"] = len(t["checked_in"])
        t["total"] = len(roster)
        t["is_in"] = checkin.roster_in(t, roster)
    ctx["teams"] = teams
    ctx["checkin_open"] = is_open()
    ctx["notice"] = (CLOSED if request.query_params.get("closed") else
                     AWAITING_APPROVAL if request.query_params.get("pending") else "")
    ctx["team_approved"] = auth.team_is_approved(ctx["ident"])
    mine = None
    if ctx["ident"]:
        mine = db.query_one("SELECT checked_in_at FROM lan_players WHERE id=%s",
                            (ctx["ident"]["player_id"],))
    ctx["my_checkin"] = receipt_time(mine["checked_in_at"]) if mine and mine["checked_in_at"] else ""
    ctx["my_team"] = next((t for t in teams if ctx["ident"] and t["id"] == ctx["ident"]["team_id"]), None)
    ctx["my_team_in"] = bool(ctx["my_team"] and ctx["my_team"]["is_in"])
    # Keeps the flat export list (and its query) out of the public page. The
    # board above is public by design, so this is tidiness, not confidentiality.
    ctx["draft_pool_on"] = ctx["is_admin"] and draft_pool_on()
    pool = _draft_pool() if ctx["draft_pool_on"] else []
    ctx["draft_pool"] = pool
    # Tab-separated and header-less: pastes straight into Pool!B4 as columns.
    ctx["draft_pool_tsv"] = "\n".join("\t".join(row) for row in pool)
    return templates.TemplateResponse(request, "checkin.html", ctx)


@router.get("/admin/checkin.csv", name="checkin_export")
def checkin_export(request: Request):
    """Staff: the draft pool as a CSV, for when the clipboard isn't an option.

    Carries the header row — this path is File > Import, where the columns need
    naming. The clipboard path omits it so the block pastes straight onto B4."""
    auth.require_admin(request)
    buf = io.StringIO()
    # Default CRLF terminator on purpose: it keeps CR in csv's quoting triggers,
    # so a name with an interior CR can't split into two rows.
    w = csv.writer(buf)
    # TEAM goes last so the sheet's B:H block keeps its place on import.
    w.writerow(POOL_COLUMNS + ["TEAM"])
    teams = {t["id"]: t["name"] for t in db.query_all(
        "SELECT id, name FROM lan_teams WHERE edition=%s", (edition(),)) or []}
    for r in _checked_in():
        w.writerow(_pool_row(r) + [safe_cell(teams.get(r["team_id"], ""))])
    return Response(
        # BOM so Excel reads it as UTF-8 on a double-click; Sheets ignores it.
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition":
                f'attachment; filename="wsdod-checkin-{date.today().isoformat()}.csv"',
        },
    )


def _refused(request: Request):
    """A browser form goes back to the page, which says why; a script gets the 409."""
    if common.wants_json(request):
        require_open()
    return RedirectResponse(str(request.url_for("checkin")) + "?closed=1", status_code=303)


def _unapproved(request: Request):
    if common.wants_json(request):
        raise HTTPException(status_code=403, detail=AWAITING_APPROVAL)
    return RedirectResponse(str(request.url_for("checkin")) + "?pending=1", status_code=303)


@router.post("/checkin/me", name="checkin_me")
def checkin_me(request: Request):
    ident = auth.require_login(request)
    if not is_open():
        return _refused(request)
    if not auth.team_is_approved(ident):
        return _unapproved(request)
    db.execute("UPDATE lan_players SET checked_in_at=%s WHERE id=%s AND checked_in_at IS NULL",
               (_utc_now(), ident["player_id"]))
    return RedirectResponse(request.url_for("checkin"), status_code=303)


@router.post("/checkin/team", name="checkin_team")
def checkin_team(request: Request):
    ident = auth.require_captain(request)
    if not is_open():
        return _refused(request)
    if not auth.team_is_approved(ident):
        return _unapproved(request)
    now = _utc_now()
    db.execute("UPDATE lan_teams SET checked_in_at=%s WHERE id=%s AND checked_in_at IS NULL",
               (now, ident["team_id"]))
    db.execute(
        "UPDATE lan_players SET checked_in_at=%s WHERE id=%s AND checked_in_at IS NULL",
        (now, ident["player_id"]),
    )
    return RedirectResponse(request.url_for("checkin"), status_code=303)


def _team_tally(team_id) -> str:
    """' (Lima Beans, 4 of 6).' for the desk's result line."""
    try:
        t = db.query_one(
            "SELECT t.name, COUNT(p.id) AS total, COUNT(p.checked_in_at) AS here FROM lan_teams t "
            "JOIN lan_players p ON p.team_id = t.id WHERE t.id=%s GROUP BY t.id, t.name", (team_id,))
    except Exception:
        t = None  # the check-in is saved; a failed count must not say otherwise
    if not t:
        return "."
    whole = " Everyone is here, so the team is folded below." if t["here"] == t["total"] else ""
    return f" ({t['name']}, {t['here']} of {t['total']}).{whole}"


@router.post("/admin/checkin/player", name="checkin_staff")
async def checkin_staff(request: Request):
    """Staff: check a player in for them, or take them back off. Works whether or
    not the desk is open, and the first check-in time still stands."""
    auth.require_admin(request)
    f = await request.form()
    pid = parse.as_int(f.get("player_id"))
    p = db.query_one("SELECT id, display_name, checked_in_at, team_id FROM lan_players WHERE id=%s AND edition=%s",
                     (pid, edition())) if pid is not None else None
    if p is None:
        raise HTTPException(400, "No such player in this edition.")
    undo = bool(f.get("undo"))
    name = p["display_name"] or "?"
    at = f"team-{p['team_id']}" if p.get("team_id") else ""
    if undo != bool(p["checked_in_at"]):
        return common.done(request, "checkin", f"{name} was already "
                           + ("off the board." if undo else "checked in."), at=at)
    if undo:
        stmt = ("UPDATE lan_players SET checked_in_at=NULL WHERE id=%s AND edition=%s", (pid, edition()))
    else:
        stmt = ("UPDATE lan_players SET checked_in_at=%s WHERE id=%s AND edition=%s "
                "AND checked_in_at IS NULL", (_utc_now(), pid, edition()))
    db.execute_all([stmt, admin_audit.stmt_request(
        request, "checkin_staff_undo" if undo else "checkin_staff", f"player:{pid}",
        "in" if undo else "out", "out" if undo else "in")])
    return common.done(request, "checkin", f"{'Took off' if undo else 'Checked in'} {name}"
                       f"{_team_tally(p.get('team_id'))}", at=at)


@router.post("/admin/checkin/team", name="checkin_staff_team")
async def checkin_staff_team(request: Request):
    """Staff: everyone on this roster is here. Ticks each player not ticked yet, so a
    player who turns out to be missing is taken off like any other."""
    auth.require_admin(request)
    tid = parse.as_int((await request.form()).get("team_id"))
    t = db.query_one("SELECT id, name FROM lan_teams WHERE id=%s AND edition=%s",
                     (tid, edition())) if tid is not None else None
    if t is None:
        raise HTTPException(400, "No such team in this edition.")
    at = f"team-{tid}"
    left = db.query_all("SELECT id, display_name FROM lan_players WHERE team_id=%s AND edition=%s "
                        "AND checked_in_at IS NULL ORDER BY display_name", (tid, edition()))
    if not left:
        return common.done(request, "checkin", f"Everyone on {t['name']} was already checked in.", at=at)
    now = _utc_now()
    stmts = []
    for p in left:
        stmts += [("UPDATE lan_players SET checked_in_at=%s WHERE id=%s AND edition=%s "
                   "AND checked_in_at IS NULL", (now, p["id"], edition())),
                  admin_audit.stmt_request(request, "checkin_staff", f"player:{p['id']}", "out", "in")]
    db.execute_all(stmts)
    return common.done(request, "checkin", f"Checked in all of {t['name']}: "
                       f"{common.listed([p['display_name'] or '?' for p in left])}.", at=at)


@router.post("/admin/checkin/open", name="checkin_open")
def checkin_open(request: Request):
    auth.require_admin(request)
    admin_audit.setting_change(request, "checkin_open", open_key(), "1")
    return common.done(request, "checkin", "Check-in is open. Players can check in now.")


@router.post("/admin/checkin/close", name="checkin_close")
def checkin_close(request: Request):
    auth.require_admin(request)
    admin_audit.setting_change(request, "checkin_close", open_key(), "0")
    return common.done(request, "checkin", "Check-in is closed.")


@router.post("/admin/checkin/draft-pool", name="checkin_draft_pool")
async def checkin_draft_pool(request: Request):
    """Staff: show or hide the draft-pool tool for this edition (on=1 shows it)."""
    auth.require_admin(request)
    f = await request.form()
    on = "1" if f.get("on") == "1" else "0"
    admin_audit.setting_change(request, "checkin_draft_pool", draft_key(), on)
    common.say(request, "The draft pool is on." if on == "1" else "The draft pool is off.")
    return RedirectResponse(str(request.url_for("checkin")) + "#desk-tools", status_code=303)


@router.post("/admin/checkin/reset", name="checkin_reset")
def checkin_reset(request: Request):
    """Staff: clear the whole board, e.g. after a test run before doors open."""
    auth.require_admin(request)
    db.execute_all([
        ("UPDATE lan_players SET checked_in_at=NULL WHERE checked_in_at IS NOT NULL AND edition=%s",
         (edition(),)),
        ("UPDATE lan_teams SET checked_in_at=NULL WHERE checked_in_at IS NOT NULL AND edition=%s",
         (edition(),)),
        admin_audit.stmt_request(request, "checkin_reset", f"edition:{edition()}"),
    ])
    return common.done(request, "checkin", "Every check-in was cleared.")
