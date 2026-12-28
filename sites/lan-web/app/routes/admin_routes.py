"""Staff-only admin: roster management + event-control hub.

Browser equivalent of tools/lan_admin.py — create teams, add/remove players,
set captains, link Discord IDs. All routes require_admin."""
import time

import pymysql
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from .. import (admin_audit, admin_registration_view, admin_runsheet, audit, auth, bracket,
                captain_reach, common, db, dropped, exports, insights, mapskip, notify, paid, parse,
                placements, seeding, servers)
from .. import registration as reg
from .. import schedule as sched
from ..checkin import roster_in
from ..config import edition_name, settings
from ..templating import templates
from . import checkin_routes, mappoll_routes

router = APIRouter()


def _staff_steam(raw) -> str:
    """A staff-typed SteamID in the registration form's spelling, or a 400.
    Bare 'X:Y:Z' and stray quotes are accepted, since that is how rosters arrive."""
    r = reg.coerce_steam_id(raw)
    if r.ok:
        return r.legacy
    if r.reason == "empty":
        raise HTTPException(400, "Player Steam ID required.")
    raise HTTPException(400, "That SteamID is not in a form we recognise. " + reg.STEAM_ID_HELP)


def _player_note(display, steam, discord) -> str:
    """One readable line of what a roster row holds, for the audit log. The
    Discord id is in it because rewriting one silently re-attributes every
    grant that took its label from the roster."""
    return f"{display or '?'} / {steam or '-'} / discord {discord or '-'}"


def _paid_mark(p) -> str:
    """The paid mark lives on the row being deleted, so the audit note keeps it."""
    return f" (paid {p['paid_at']})" if p.get("paid_at") else ""


def _team_note(name, tag) -> str:
    return f"{name or '?'} [{tag or '-'}]"


def _effective_masters(exclude: int | None = None) -> set:
    """Masters who are also staff. is_master_admin is conjoined with is_admin,
    so a master holding neither an env grant nor a lan_admins row can publish
    nothing — counting the master list alone would overstate it."""
    staff = set(settings.admin_discord_ids) | auth.db_admin_ids()
    return set(settings.master_admin_discord_ids) & (staff - {exclude})


def _staff_view(me: int) -> tuple[list[dict], list[dict]]:
    """Returns (current admins, promotable players).

    Admins merge env bootstrap ids with web-granted rows; labels resolve from
    the roster where a Discord id is linked. Config admins are never removable;
    you can't revoke yourself (so you can't lock yourself out)."""
    roster = {
        int(p["discord_id"]): p
        for p in db.query_all(
            "SELECT p.discord_id, p.display_name, t.name AS team "
            "FROM lan_players p JOIN lan_teams t ON t.id = p.team_id "
            "WHERE p.discord_id IS NOT NULL AND p.edition = %s",
            (settings.edition,),
        )
    }
    db_rows = {int(r["discord_id"]): r for r in auth.list_db_admins()}
    env_ids = set(settings.admin_discord_ids)
    master_ids = set(settings.master_admin_discord_ids)
    admins = []
    for did in sorted(env_ids | set(db_rows)):
        rp = roster.get(did)
        row = db_rows.get(did)
        label = (row and row.get("label")) or (rp and rp["display_name"]) or None
        is_env = did in env_ids
        admins.append({
            "discord_id": did,
            "label": label,
            "team": rp["team"] if rp else None,
            "source": "config" if is_env else "web",
            # Masters alone can tick an award onto the public board, and the row
            # looked identical to ordinary staff. Env-only, so there is nothing
            # to grant here — it is reported, not editable.
            "is_master": did in master_ids,
            # Only the when; who granted it is a bare snowflake here and a named
            # actor in the staff action log.
            "granted_at": row.get("added_at") if row else None,
            "is_self": did == me,
            "removable": (not is_env) and did != me,
            # A config admin who also has a table row: the row does nothing,
            # and /staff/remove refuses env ids, so nothing else can clear it.
            "stale_row": is_env and did in db_rows,
        })
    taken = env_ids | set(db_rows)
    candidates = [
        {"discord_id": did, "display_name": p["display_name"], "team": p["team"]}
        for did, p in sorted(roster.items(), key=lambda kv: (kv[1]["team"] or "", kv[1]["display_name"]))
        if did not in taken
    ]
    return admins, candidates


def _open_result_flags() -> list[dict]:
    """Empty if the table is not there yet, so the staff page still opens."""
    from .. import result_flags
    try:
        flags = result_flags.open_flags()
        for f in flags:
            f["match"] = result_flags.match(f["scope"], f["ref"]) or {}
        return flags
    except Exception:
        return []


def field_not_checked_in(teams: list[dict], drawn: bool) -> int:
    """Teams the check-in board lists (event_field.where(): the drawn teams once a schedule
    exists, else every approved one) that are not checked in yet."""
    field = [t for t in teams if (t["scheduled"] if drawn else not (t["pending"] or t.get("refused") is not None))]
    return sum(1 for t in field if not roster_in(t, t.get("players") or []))


def _load_teams(matches: list[dict] | None = None) -> list[dict]:
    """This edition's teams with their roster rows, each marked pending, refused and scheduled."""
    teams = db.query_all(
        "SELECT id, name, tag, seed, registered_by, approved_at, checked_in_at FROM lan_teams "
        "WHERE edition=%s ORDER BY COALESCE(seed, 999), name", (settings.edition,))
    if matches is None:
        matches = sched.get_matches()
    scheduled = {i for m in matches for i in (m["team_a_id"], m["team_b_id"])}
    for t in reg.mark_refused(teams):
        t["pending"] = admin_registration_view.waiting(t)
        t["scheduled"] = t["id"] in scheduled
        t["players"] = db.query_all(
            "SELECT id, display_name, discord_id, steam_id, is_captain, is_sub, checked_in_at "
            "FROM lan_players WHERE team_id=%s ORDER BY is_captain DESC, is_sub, display_name",
            (t["id"],),
        )
    return teams


def _pending_takedowns() -> int:
    """Zero if the table is not there yet, so the staff page still opens."""
    try:
        row = db.query_one("SELECT COUNT(*) AS n FROM lan_photo_removal_requests WHERE status='pending'")
    except Exception:
        return 0
    return int((row or {}).get("n") or 0)


@router.get("/admin", name="admin")
def admin_home(request: Request):
    """The staff landing page: what needs staff now, the run sheet, the announcement.
    Rosters and staff access have their own pages."""
    auth.require_admin(request)
    matches = sched.get_matches()
    teams = _load_teams(matches)
    fee = paid.annotate(teams)
    published = {f: seeding.is_published(f) for f in (
        "seeding_results_published", "map_skip_results_published", "schedule_sat_published",
        "schedule_sun_published", "stats_published", "awards_published")}
    run_sheet = admin_runsheet.build(
        reg=reg.status(), teams=sum(1 for t in teams if t["refused"] is None), pending=sum(1 for t in teams if t["pending"]),
        unpaid=fee["unpaid"], checkin_open=checkin_routes.is_open(),
        not_checked_in=field_not_checked_in(teams, drawn=bool(matches)),
        skip_poll_open=mapskip.poll_is_open(), skip_map=mapskip.locked_skip_map(),
        seed_poll_open=seeding.poll_is_open(), seeds_locked=sched.seeds_locked(),
        matches=matches, bracket_rows=bracket.get_bracket(),
        champion=placements.bracket_champion(), placements_set=bool(placements.get_placements()),
        stats_published=published["stats_published"], awards_published=published["awards_published"],
        every_map_played=mappoll_routes.every_map_played())
    ctx = common.base_ctx(request, "admin")
    ctx.update(
        run_sheet=run_sheet,
        pending_teams=sum(1 for t in teams if t["pending"]),
        pending_takedowns=_pending_takedowns(),
        stalled=insights.needs_you(),
        hours=insights.hours_text,
        announcement=seeding.get_setting("announcement") or "",
        crosspost_configured=bool(settings.discord_webhook_url),
        crosspost_result=request.query_params.get("dw"),
        published=published,
        stats_edition=edition_name(),
        result_flags=_open_result_flags(),
        seeds_moved=bracket.seeds_moved_quietly(),
        stranded=servers.stranded(),
    )
    return templates.TemplateResponse(request, "admin.html", ctx)


ROSTERS_RESULT = "rosters_result"


def _rosters_back(request: Request, text: str, ok: bool = True,
                  team: int | None = None, link: str | None = None) -> RedirectResponse:
    """Back to the rosters page with one result line, opened at the team acted on."""
    request.session[ROSTERS_RESULT] = {"text": text[:300], "ok": bool(ok), "team": team,
                                       "link": link}
    anchor = f"#team-{team}" if team is not None else ""
    return RedirectResponse(str(request.url_for("admin_rosters")) + anchor, status_code=303)


def _csv_download(what: str, body: str) -> Response:
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="wsdod-{what}-{settings.edition}.csv"',
        "Cache-Control": "no-store"})


@router.get("/admin/export/schedule.csv", name="admin_export_schedule")
def admin_export_schedule(request: Request):
    """Staff: every group match with its server, map and result."""
    auth.require_admin(request)
    return _csv_download("schedule", exports.schedule_csv())


@router.get("/admin/export/playoffs.csv", name="admin_export_playoffs")
def admin_export_playoffs(request: Request):
    """Staff: every playoff series with its maps won and winner."""
    auth.require_admin(request)
    return _csv_download("playoffs", exports.playoffs_csv())


@router.get("/admin/export/standings.csv", name="admin_export_standings")
def admin_export_standings(request: Request):
    """Staff: the group standings, in the order the schedule page ranks them."""
    auth.require_admin(request)
    return _csv_download("standings", exports.standings_csv())


@router.get("/admin/export/free-agents.csv", name="admin_export_free_agents")
def admin_export_free_agents(request: Request):
    """Staff: everyone on the free-agent list, with the SteamID the public may not see."""
    auth.require_admin(request)
    return _csv_download("free-agents", exports.free_agents_csv())


@router.get("/admin/export/results-log.csv", name="admin_export_results_log")
def admin_export_results_log(request: Request):
    """Staff: every result report, edit and undo this edition, not just the page's newest."""
    auth.require_admin(request)
    return _csv_download("results-log", exports.result_log_csv())


@router.get("/admin/export/staff-log.csv", name="admin_export_staff_log")
def admin_export_staff_log(request: Request, action: str = "", target: str = ""):
    """Staff: the staff log under the same filter as its page."""
    auth.require_admin(request)
    return _csv_download("staff-log", exports.staff_log_csv(
        (action or "").strip()[:48], (target or "").strip()[:160]))


@router.get("/admin/rosters", name="admin_rosters")
def admin_rosters(request: Request):
    """Every team's roster, editable, and the add-team form."""
    auth.require_admin(request)
    teams = _load_teams()
    # The seats reg.roster_used counts (players plus invites still waiting), in one query.
    waiting = {r["team_id"]: int(r["n"]) for r in db.query_all(
        "SELECT team_id, COUNT(*) AS n FROM lan_invites WHERE edition=%s AND accepted_at IS NULL "
        "AND revoked_at IS NULL GROUP BY team_id", (settings.edition,))}
    gone = dropped.teams()
    for t in teams:
        t["used"] = len(t["players"]) + waiting.get(t["id"], 0)
        t["dropped"] = t["id"] in gone
    ctx = common.base_ctx(request, "admin")
    ctx.update(teams=teams, total_players=sum(len(t["players"]) for t in teams),
               stats_edition=edition_name(), roster_max=reg.terms().roster_max,
               roster_window=reg.roster_status(),
               result=request.session.pop(ROSTERS_RESULT, None))
    return templates.TemplateResponse(request, "admin_rosters.html", ctx)


@router.get("/admin/staff-access", name="admin_staff_access")
def admin_staff_access(request: Request):
    """Who is staff, who is master, and the grant and revoke forms."""
    me = auth.require_admin(request)
    admins, admin_candidates = _staff_view(int(me))
    ctx = common.base_ctx(request, "admin")
    ctx.update(admins=admins, admin_candidates=admin_candidates,
               can_manage=auth.is_master_admin(request))
    return templates.TemplateResponse(request, "admin_staff_access.html", ctx)


PUBLISHED_AS = {
    "seeding_results_published": "the seeds are",
    "map_skip_results_published": "the map-skip results are",
    "schedule_sat_published": "the group schedule is",
    "schedule_sun_published": "the playoff bracket is",
    "stats_published": "the player stats are",
    "awards_published": "the awards board is",
}


@router.post("/admin/publish", name="admin_publish")
async def admin_publish(request: Request):
    """Toggle a public-reveal gate (seeding/map-skip results, Sat/Sun schedule).
    Reversible: publish to reveal, unpublish to pull it back. Redirects to the
    page the button was on (validated to a local path) so staff stay in place."""
    auth.require_admin(request)
    f = await request.form()
    flag = (f.get("flag") or "").strip()
    if flag not in seeding.PUBLISH_FLAGS:
        raise HTTPException(400, "Unknown publish target.")
    key = seeding.flag_key(flag)
    was = seeding.is_published(flag)
    now = bool(f.get("publish"))
    stmts = [seeding.set_setting_stmt(key, "1" if now else "0")]
    # Every individual award tick is logged; "made the whole board public" is the
    # larger act and was the one with no record. The read is not atomic with the
    # write, so simultaneous posts can still each log the same flip.
    if now != was:
        stmts.append(admin_audit.stmt_request(request, "publish_flag", key, int(was), int(now)))
    db.execute_all(stmts)
    what = PUBLISHED_AS[flag]
    if flag == "seeding_results_published" and now and seeding.poll_is_open():
        common.say(request, "Saved. The seeds will show once the vote is closed.")
    elif now == was:
        common.say(request, f"Nothing changed: {what} {'already public' if now else 'already hidden'}.")
    else:
        common.say(request, f"Saved: {what} {'public now' if now else 'hidden from the public again'}.")
    target = common.safe_next(f.get("next")) or str(request.url_for("admin"))
    return RedirectResponse(target, status_code=303)


@router.post("/admin/announce", name="admin_announce")
async def admin_announce(request: Request):
    """Set or clear the site-wide broadcast strip shown on every page, and
    cross-post it to Discord unless staff untick the box.

    Only new or edited text posts — staff re-save this form routinely, and a
    live event is the worst place to double-ping a role. Clearing never posts.
    The skip is reported back, never silent: staff must be able to tell a ping
    from a no-op. Read-then-compare is not atomic, so a genuine double-submit
    can still double-post; the form disables its buttons to make that unlikely."""
    auth.require_admin(request)
    f = await request.form()
    text = (f.get("announcement") or "").strip()[:240].strip()
    previous = (seeding.get_setting("announcement") or "").strip()
    stmts = [seeding.set_setting_stmt("announcement", text)]
    # The strip is on every page, so setting or clearing it is a site-wide act.
    # A re-save of the same words is not a decision and gets no row.
    if text != previous:
        stmts.append(admin_audit.stmt_request(request, "announce", "announcement",
                                              previous or None, text or None))
    db.execute_all(stmts)
    target = str(request.url_for("admin"))
    common.say(request, "The strip has not changed." if text == previous else
               "The strip now shows on every page." if text else "The strip is off every page.")
    if text and f.get("crosspost"):
        if text == previous:
            target += "?dw=skip"
        else:
            # post_announcement does blocking urllib I/O — keep it off the event loop.
            ok = await run_in_threadpool(notify.post_announcement, text)
            target += "?dw=ok" if ok else "?dw=fail"
    return RedirectResponse(target, status_code=303)


@router.get("/admin/audit", name="audit_log")
def audit_view(request: Request):
    """Retired page: match results are a tab of the Logs page now."""
    auth.require_admin(request)
    return RedirectResponse(_results_tab(request), status_code=302)


def _results_tab(request: Request) -> str:
    return str(request.url_for("admin_audit_log")) + "?view=results"


@router.post("/admin/audit/undo", name="audit_undo")
async def audit_undo(request: Request):
    me = auth.require_admin(request)
    f = await request.form()
    aid = parse.as_int(f.get("audit_id"))
    if aid is None:
        raise HTTPException(400, "An audit id is required.")
    try:
        audit.undo(aid, int(me), request)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    common.say(request, "Undone. The match has the result it had before that entry.")
    return RedirectResponse(_results_tab(request), status_code=303)


AUDIT_PAGE = 50


@router.get("/admin/audit-log", name="admin_audit_log")
def admin_audit_log(request: Request, page: int = 1, action: str = "", target: str = "",
                    view: str = ""):
    """The Logs page: two records on two tabs.

    Staff changes (the default) are award ticks, retitles, staff grants, newest
    first. Filterable because it is not evenly interesting: one weekend of award
    ticks buries every staff grant, so the rare decisions fall off the first page.
    Nothing there is reversible, so that tab is read-only by design.

    Match results (?view=results) are the newest result reports and edits, each
    with an undo."""
    auth.require_admin(request)
    ctx = common.base_ctx(request, "admin")
    if view == "results":
        ctx.update(view="results", rows=exports.label_result_rows(audit.recent(200)))
        return templates.TemplateResponse(request, "admin_audit.html", ctx)
    page = max(1, page)
    action = (action or "").strip()[:48]
    target = (target or "").strip()[:160]
    total = admin_audit.count(action, target)
    ctx.update(
        view="staff",
        rows=admin_audit.recent(AUDIT_PAGE, (page - 1) * AUDIT_PAGE, action, target),
        page=page,
        pages=max(1, -(-total // AUDIT_PAGE)),
        total=total,
        action_counts=admin_audit.action_counts(),
        f_action=action,
        f_target=target,
        filtered=bool(action or target),
        label=admin_audit.label,
        when=admin_registration_view.when,
    )
    return templates.TemplateResponse(request, "admin_audit.html", ctx)


@router.get("/admin/photo-requests", name="photo_requests")
def photo_requests(request: Request):
    """Retired page: takedown requests are handled in the staff block on Photos."""
    auth.require_admin(request)
    return RedirectResponse(_takedowns(request), status_code=302)


def _takedowns(request: Request) -> str:
    return str(request.url_for("gallery")) + "#takedowns"


@router.post("/admin/photo-requests/handled", name="photo_request_handled")
async def photo_request_handled(request: Request):
    me = auth.require_admin(request)
    f = await request.form()
    req_id = parse.as_int(f.get("request_id"))
    if req_id is None:
        raise HTTPException(400, "A request id is required.")
    # Closing a takedown request is a decision about someone else's photo, so it
    # gets a record. Re-posting the button on one already handled changes
    # nothing and must not log that it did.
    if not db.query_one(
        "SELECT id FROM lan_photo_removal_requests WHERE id=%s AND status='pending'",
        (req_id,),
    ):
        common.say(request, "That request was already handled.")
        return RedirectResponse(_takedowns(request), status_code=303)
    db.execute_all([
        ("UPDATE lan_photo_removal_requests SET status='handled', handled_by=%s, "
         "handled_at=NOW() WHERE id=%s AND status='pending'", (int(me), req_id)),
        admin_audit.stmt_request(request, "photo_request_handled", f"request:{req_id}",
                                 "pending", "handled"),
    ])
    common.say(request, "Request marked as handled.")
    return RedirectResponse(_takedowns(request), status_code=303)


@router.post("/admin/staff/add", name="admin_grant")
async def admin_grant(request: Request):
    granter = auth.require_master_admin(request)
    f = await request.form()
    did = parse.snowflake(f.get("discord_id"))
    if did is None:
        raise HTTPException(400, "A numeric Discord ID is required.")
    # A row for an env admin grants nothing and cannot be revoked here, so
    # creating one only leaves something stuck in the table.
    if did in settings.admin_discord_ids:
        raise HTTPException(400, "Already staff from the server environment — "
                                 "there is nothing to grant here.")
    label = common.clean_text(f.get("label"), 64) or None
    if not label:  # fall back to the roster alias, if this id is on a team
        rp = db.query_one("SELECT display_name FROM lan_players WHERE discord_id=%s LIMIT 1", (did,))
        label = rp["display_name"] if rp else None
    db.execute_all([
        ("INSERT INTO lan_admins (discord_id, label, added_by) VALUES (%s, %s, %s) "
         "ON DUPLICATE KEY UPDATE label = COALESCE(VALUES(label), label)",
         (did, label, int(granter))),
        admin_audit.stmt_request(request, "staff_add", did, None, label),
    ])
    return common.done(request, "admin_staff_access", f"{label or did} is now staff.")


@router.post("/admin/staff/remove", name="admin_revoke")
async def admin_revoke(request: Request):
    me = auth.require_master_admin(request)
    f = await request.form()
    did = parse.snowflake(f.get("discord_id"))
    if did is None:
        raise HTTPException(400, "A numeric Discord ID is required.")
    if did == int(me):
        raise HTTPException(400, "You can't revoke your own staff access.")
    # Config (env) admins aren't in this table, so the DELETE could never touch
    # them — but it also could not say so, and audited the refusal as a
    # revocation. Refuse loudly instead; the lockout guard is unchanged.
    if did in settings.admin_discord_ids:
        raise HTTPException(400, "Config admins are set in the server environment "
                                 "and can't be revoked here.")
    prior = db.query_one("SELECT label FROM lan_admins WHERE discord_id=%s", (did,))
    if prior is None:  # nothing to revoke; an audit row here asserts a change that never happened
        return common.done(request, "admin_staff_access", "Nothing changed: that account was not staff.", ok=False)
    # Master authority rides on staff access, so revoking the last effective one
    # leaves nobody able to publish an award and no web path back. Only that
    # terminal state is refused — every other master stays revocable, and this
    # changes no one's authority over anyone.
    if did in settings.master_admin_discord_ids and not _effective_masters(exclude=did):
        raise HTTPException(400, "That is the last master admin — revoking it would "
                                 "leave nobody able to publish an award.")
    db.execute_all([
        ("DELETE FROM lan_admins WHERE discord_id=%s", (did,)),
        admin_audit.stmt_request(request, "staff_remove", did, prior["label"], None),
    ])
    return common.done(request, "admin_staff_access", f"{prior['label'] or did} is no longer staff.")


@router.post("/admin/staff/clear-row", name="admin_clear_stale_row")
async def admin_clear_stale_row(request: Request):
    """Delete a lan_admins row belonging to someone who is ALSO a config admin.

    Not a revocation and it must not read as one — the env grant is what makes
    them staff and is untouched. The row is a leftover from before their id went
    into LAN_ADMIN_DISCORD_IDS; /staff/remove refuses env ids outright, so
    without this there is no way to clear it."""
    auth.require_admin(request)
    f = await request.form()
    did = parse.snowflake(f.get("discord_id"))
    if did is None:
        raise HTTPException(400, "A numeric Discord ID is required.")
    if did not in settings.admin_discord_ids:
        raise HTTPException(400, "That id is not a config admin — Revoke is the "
                                 "control for a web grant.")
    prior = db.query_one("SELECT label FROM lan_admins WHERE discord_id=%s", (did,))
    if prior is None:  # nothing there; a row here would assert a delete that never ran
        return common.done(request, "admin_staff_access", "That leftover row is already gone.", ok=False)
    db.execute_all([
        ("DELETE FROM lan_admins WHERE discord_id=%s", (did,)),
        admin_audit.stmt_request(request, "staff_row_clear", did, prior["label"], None),
    ])
    return common.done(request, "admin_staff_access",
                       f"Cleared the leftover row for {prior['label'] or did}. They are still staff.")


def _over_cap() -> str:
    """The warning that belongs with a team staff add past the cap, or ''."""
    try:
        cap, places = reg.terms().team_cap, reg.team_count()
    except Exception:
        return ""  # the team is saved; a failed count must not say otherwise
    if not cap or places <= cap:
        return ""
    return (f" That makes {places} teams against a cap of {cap}. Raise the cap on Edition and terms, "
            "or registration stays full and the public count stops at the cap.")


@router.post("/admin/team/add", name="admin_team_add")
async def team_add(request: Request):
    auth.require_admin(request)
    f = await request.form()
    name = common.clean_text(f.get("name"), 64)
    if not name:
        raise HTTPException(400, "Team name required.")
    tag = common.clean_text(f.get("tag"), 16) or None
    try:
        team_id = db.execute_all([
            ("INSERT INTO lan_teams (edition, name, tag) VALUES (%s, %s, %s)",
             (settings.edition, name, tag)),
            admin_audit.stmt_request(request, "team_add", f"team:{name}",
                                     None, _team_note(name, tag)),
        ])
    except db.IntegrityError as e:
        if db.integrity_cause(e) != "name":
            raise
        raise HTTPException(400, f"A team called {name} already exists in {edition_name()}.")
    return _rosters_back(request, f"Added {name}. It has no players yet.{_over_cap()}", team=team_id)


@router.post("/admin/team/edit", name="admin_team_edit")
async def team_edit(request: Request):
    auth.require_admin(request)
    f = await request.form()
    team_id = parse.as_int(f.get("team_id"))
    if team_id is None:
        raise HTTPException(400, "A team id is required.")
    name = common.clean_text(f.get("name"), 64)
    if not name:
        raise HTTPException(400, "Team name required.")
    tag = common.clean_text(f.get("tag"), 16) or None
    prior = db.query_one("SELECT name, tag FROM lan_teams WHERE id=%s AND edition=%s",
                         (team_id, settings.edition))
    if prior is None:  # gone, or another edition's: nothing to change and nothing to record
        return _rosters_back(request, "That team is not in this edition any more. Nothing changed.", ok=False)
    before = _team_note(prior["name"], prior["tag"])
    after = _team_note(name, tag)
    stmts = [("UPDATE lan_teams SET name=%s, tag=%s WHERE id=%s AND edition=%s",
              (name, tag, team_id, settings.edition))]
    if before != after:
        stmts.append(admin_audit.stmt_request(request, "team_edit", f"team:{team_id}",
                                              before, after))
    try:
        db.execute_all(stmts)
    except db.IntegrityError as e:
        if db.integrity_cause(e) != "name":
            raise
        raise HTTPException(400, f"A team called {name} already exists in {edition_name()}.")
    if before == after:
        return _rosters_back(request, f"Nothing changed: the team is already {after}.", team=team_id)
    return _rosters_back(request, f"Renamed {before} to {after}.", team=team_id)


@router.post("/admin/team/delete", name="admin_team_delete")
async def team_delete(request: Request):
    auth.require_admin(request)
    f = await request.form()
    team_id = parse.as_int(f.get("team_id"))
    if team_id is None:
        raise HTTPException(400, "A team id is required.")
    prior = db.query_one("SELECT name, tag FROM lan_teams WHERE id=%s AND edition=%s",
                         (team_id, settings.edition))
    if prior is None:  # nothing to delete; a row here asserts a change that never happened
        return _rosters_back(request, "That team is not in this edition any more. Nothing changed.", ok=False)
    # The roster goes with the team and leaves no trace of its own, so the names
    # are in the row: this is the only record that those players were ever here.
    roster = db.query_all(
        "SELECT display_name, paid_at FROM lan_players WHERE team_id=%s AND edition=%s "
        "ORDER BY display_name", (team_id, settings.edition))
    note = _team_note(prior["name"], prior["tag"])
    if roster:
        note += " · " + ", ".join((p["display_name"] or "?") + _paid_mark(p) for p in roster)
    try:
        db.execute_all([
            ("DELETE FROM lan_teams WHERE id=%s AND edition=%s",
             (team_id, settings.edition)),  # players cascade
            admin_audit.stmt_request(request, "team_delete", f"team:{team_id}", note, None),
        ])
    except pymysql.err.IntegrityError:
        raise HTTPException(400, f"{prior['name']} is in the schedule or the bracket, so it "
                                 "cannot be deleted. Use Team dropped on the rosters page to "
                                 "forfeit its remaining matches instead.")
    lost = f" and its {len(roster)} player{'' if len(roster) == 1 else 's'}" if roster else ""
    return _rosters_back(request, f"Deleted {prior['name']}{lost}.")


@router.post("/admin/team/drop", name="admin_team_drop")
async def team_drop(request: Request):
    """A team that left mid-event: its unplayed matches become forfeit wins for its
    opponents. Results it already played stand, and it keeps its place and the seed
    it earned; a playoff series it is drawn into later is forfeited by itself."""
    auth.require_admin(request)
    f = await request.form()
    team_id = parse.as_int(f.get("team_id"))
    if team_id is None:
        raise HTTPException(400, "A team id is required.")
    t = reg.team(team_id)
    if t is None:
        return _rosters_back(request, "That team is not in this edition.", ok=False)
    if not sched.matches_exist():
        return _rosters_back(request, f"There is no draw yet, so {t['name']} has no matches to "
                                      "forfeit. Delete the team instead.", ok=False, team=team_id)
    again = team_id in dropped.teams()
    try:
        group = dropped.forfeit_group(team_id, request)
        if not again:
            admin_audit.log_request(request, "team_drop", f"team:{team_id}", None, t["name"])
        playoff = dropped.settle().get(team_id, 0)
    except ValueError as e:
        return _rosters_back(request, f"Stopped: {e}", ok=False, team=team_id)
    later = "Any playoff series it is drawn into later is forfeited by itself."
    if not (group or playoff):
        return _rosters_back(request, f"{t['name']} is marked as dropped and has no unplayed match to "
                                      f"forfeit now. {later}", team=team_id)
    done = f"{group} group match{'' if group == 1 else 'es'} and {playoff} playoff series"
    return _rosters_back(request, f"Dropped {t['name']}: {done} recorded as forfeit wins for "
                                  f"the opponents. {later}", team=team_id)


@router.post("/admin/team/return", name="admin_team_return")
async def team_return(request: Request):
    """Takes the dropped mark off, for a team dropped by mistake. Forfeits already
    recorded stay until staff correct them."""
    auth.require_admin(request)
    team_id = parse.as_int((await request.form()).get("team_id"))
    t = reg.team(team_id) if team_id is not None else None
    if t is None or team_id not in dropped.teams():
        return _rosters_back(request, "That team is not marked as dropped.", ok=False)
    admin_audit.log_request(request, "team_return", f"team:{team_id}", None, t["name"])
    return _rosters_back(request, f"{t['name']} is no longer marked as dropped. Forfeits already "
                                  "recorded stand; undo or correct them one by one.", team=team_id)


@router.post("/admin/player/add", name="admin_player_add")
async def player_add(request: Request):
    auth.require_admin(request)
    f = await request.form()
    team_id = parse.as_int(f.get("team_id"))
    if team_id is None:
        raise HTTPException(400, "A team id is required.")
    display = common.clean_text(f.get("display_name"), 64)
    if not display:
        raise HTTPException(400, "Player alias required.")
    steam = _staff_steam(f.get("steam_id"))
    owner = reg.steam_owner(reg.steam_key(steam))
    if owner:
        raise HTTPException(400, f"That SteamID is already {owner} in {edition_name()}.")
    discord = parse.snowflake(f.get("discord_id"))
    if discord is None and (f.get("discord_id") or "").strip():
        raise HTTPException(400, "That Discord ID is not a number. Leave it empty, or paste "
                                 "only the digits.")
    is_cap = 1 if f.get("is_captain") else 0
    is_sub = 1 if f.get("is_sub") else 0
    if is_cap and is_sub:
        raise HTTPException(400, "A captain cannot also be a substitute. Tick one or neither.")
    stmts = []
    if is_cap:  # one captain per team
        stmts.append(("UPDATE lan_players SET is_captain=0 WHERE team_id=%s", (team_id,)))
    stmts.append(
        ("INSERT INTO lan_players (team_id, display_name, discord_id, steam_id, is_captain, is_sub, "
         "edition) VALUES (%s, %s, %s, %s, %s, %s, %s)",
         (team_id, display, discord, steam, is_cap, is_sub, settings.edition)))
    note = _player_note(display, steam, discord) + (" (sub)" if is_sub else "")
    over = _over_roster_max(team_id)
    if over:
        note += f" (over roster max: {over})"
    stmts.append(admin_audit.stmt_request(request, "player_add", f"team:{team_id}", None, note))
    try:
        db.execute_all(stmts)
    except db.IntegrityError as e:
        cause = db.integrity_cause(e)
        if cause == "discord":
            raise HTTPException(400, f"That Discord ID is already on a {edition_name()} team.")
        if cause == "steam":
            raise HTTPException(400, f"That SteamID is already on a {edition_name()} team.")
        if cause == "foreign_key":
            # The edition is in the foreign key too, so a team from a past event refuses here.
            raise HTTPException(400, f"That team is not in {edition_name()}.")
        raise
    if over:
        return _rosters_back(request, f"Added {display}. This puts the team at {over}, "
                                      "over the roster max.", False, team_id)
    return _rosters_back(request, f"Added {display}.", team=team_id)


def _over_roster_max(team_id: int) -> str:
    """"9 of 8" when one more player takes the team past the roster max, else "".
    Staff may go over; the count only warns, so a failed read adds nothing."""
    try:
        cap = reg.terms().roster_max
        after = reg.roster_used(team_id) + 1
    except Exception:
        return ""
    return f"{after} of {cap}" if after > cap else ""


@router.post("/admin/player/edit", name="admin_player_edit")
async def player_edit(request: Request):
    """Edit an existing player's alias. SteamID and Discord changes go through
    the identity page, which requires a reason and refuses a value already held."""
    auth.require_admin(request)
    f = await request.form()
    pid = parse.as_int(f.get("player_id"))
    if pid is None:
        raise HTTPException(400, "A player id is required.")
    if "steam_id" in f or "discord_id" in f:
        raise HTTPException(400, "SteamID and Discord are changed on the Player identity "
                                 "page, with a reason.")
    display = common.clean_text(f.get("display_name"), 64)
    if not display:
        raise HTTPException(400, "Player alias required.")
    prior = db.query_one(
        "SELECT display_name, steam_id, discord_id, team_id FROM lan_players WHERE id=%s AND edition=%s",
        (pid, settings.edition))
    if prior is None:  # gone, or another edition's: nothing to change and nothing to record
        return _rosters_back(request, "That player is not on a roster in this edition. Nothing changed.", ok=False)
    stmts = [("UPDATE lan_players SET display_name=%s WHERE id=%s AND edition=%s",
              (display, pid, settings.edition))]
    if prior["display_name"] != display:
        stmts.append(admin_audit.stmt_request(
            request, "player_edit", f"player:{pid}",
            _player_note(prior["display_name"], prior["steam_id"], prior["discord_id"]),
            _player_note(display, prior["steam_id"], prior["discord_id"])))
    db.execute_all(stmts)
    team = prior.get("team_id")
    if prior["display_name"] == display:
        return _rosters_back(request, f"Nothing changed: the alias is already {display}.", team=team)
    return _rosters_back(request, f"{prior['display_name']} is now {display}.", team=team)


@router.post("/admin/player/delete", name="admin_player_delete")
async def player_delete(request: Request):
    auth.require_admin(request)
    f = await request.form()
    pid = parse.as_int(f.get("player_id"))
    if pid is None:
        raise HTTPException(400, "A player id is required.")
    prior = db.query_one(
        "SELECT display_name, steam_id, discord_id, paid_at, team_id, is_captain FROM lan_players "
        "WHERE id=%s AND edition=%s", (pid, settings.edition))
    if prior is None:  # nothing to delete; a row here asserts a change that never happened
        return _rosters_back(request, "That player is not on a roster in this edition. Nothing changed.", ok=False)
    if prior.get("is_captain") and db.query_one(
            "SELECT 1 FROM lan_players WHERE team_id=%s AND edition=%s AND id<>%s LIMIT 1",
            (prior.get("team_id"), settings.edition, pid)):
        raise HTTPException(400, "That player is the captain. Make another player captain first.")
    db.execute_all([
        ("DELETE FROM lan_players WHERE id=%s AND edition=%s", (pid, settings.edition)),
        admin_audit.stmt_request(request, "player_delete", f"player:{pid}",
                                 _player_note(prior["display_name"], prior["steam_id"],
                                              prior["discord_id"]) + _paid_mark(prior), None),
    ])
    return _rosters_back(request, f"Removed {prior['display_name'] or 'the player'}.",
                         team=prior.get("team_id"))


# The seat count read inside an UPDATE of lan_players: MySQL refuses a subquery on the
# table being updated unless it is materialised as a derived table first.
_ROOM_FOR_MOVE = (
    "(SELECT n FROM (SELECT COUNT(*) AS n FROM lan_players WHERE team_id=%s AND edition=%s) "
    "AS seated) + (SELECT COUNT(*) FROM lan_invites WHERE team_id=%s AND edition=%s "
    "AND accepted_at IS NULL AND revoked_at IS NULL) < %s")


@router.post("/admin/player/move", name="admin_player_move")
async def player_move(request: Request):
    """Move one roster row to another team. The row itself moves, so its paid mark,
    rules acceptance, Steam proof and check-in go with the player."""
    auth.require_admin(request)
    f = await request.form()
    pid = parse.as_int(f.get("player_id"))
    dest = parse.as_int(f.get("team_id"))
    if pid is None or dest is None:
        raise HTTPException(400, "A player id and a team id are required.")
    p = db.query_one(
        "SELECT p.display_name, p.team_id, p.is_captain, p.is_sub, t.name AS team_name "
        "FROM lan_players p JOIN lan_teams t ON t.id = p.team_id AND t.edition = p.edition "
        "WHERE p.id=%s AND p.edition=%s", (pid, settings.edition))
    if p is None:
        return _rosters_back(request, "That player is not on a roster in this edition.", ok=False)
    to = reg.team(dest)
    name = p["display_name"] or "?"
    if to is None:
        return _rosters_back(request, "Pick a team in this edition.", ok=False, team=p["team_id"])
    if p["team_id"] == dest:
        return _rosters_back(request, f"{name} is already on {to['name']}.", ok=False, team=dest)
    if p["is_captain"]:
        return _rosters_back(request, f"{name} is the captain of {p['team_name']}. Make someone "
                                      "else captain first, then move them.", ok=False,
                             team=p["team_id"])
    roster_max = reg.terms().roster_max
    full = f"{to['name']} has no free seat ({roster_max} max, pending invites included)."
    if reg.roster_used(dest) >= roster_max:
        return _rosters_back(request, full, ok=False, team=p["team_id"])
    is_sub = 1 if f.get("is_sub") else 0
    role = " as a substitute" if is_sub else ""
    moved = ("id=%s AND edition=%s AND team_id=%s", (pid, settings.edition, dest))
    try:
        db.execute_all([
            reg.team_row_lock(dest),
            ("UPDATE lan_players SET team_id=%s, is_sub=%s WHERE id=%s AND edition=%s "
             f"AND team_id=%s AND is_captain=0 AND {_ROOM_FOR_MOVE}",
             (dest, is_sub, pid, settings.edition, p["team_id"], *reg.roster_room_params(dest))),
            admin_audit.guarded_stmt_request(
                request, "player_move", f"player:{pid}", f"{name} on {p['team_name']}",
                f"{name} on {to['name']}{role}", table="lan_players", where=moved[0],
                where_params=moved[1]),
        ])
    except db.IntegrityError:
        return _rosters_back(request, f"{name} could not be moved: the database refused it.",
                             ok=False, team=p["team_id"])
    if not db.query_one(f"SELECT id FROM lan_players WHERE {moved[0]}", moved[1]):
        return _rosters_back(request, full, ok=False, team=p["team_id"])
    return _rosters_back(request, f"Moved {name} from {p['team_name']} to {to['name']}{role}. "
                                  "Paid mark, rules, Steam proof and check-in went with them.",
                         team=dest)


@router.post("/admin/team/invite", name="admin_team_invite")
async def team_invite(request: Request):
    """Staff make an invite link for a team, as its captain would. The link is
    shown once, here; the captain sees it waiting on their page and can cancel it."""
    auth.require_admin(request)
    f = await request.form()
    team_id = parse.as_int(f.get("team_id"))
    if team_id is None:
        raise HTTPException(400, "A team id is required.")
    t = reg.team(team_id)
    if t is None:
        return _rosters_back(request, "That team is not in this edition.", ok=False)
    if not (rs := reg.roster_status())["open"]:
        return _rosters_back(request, f"{rs['reason']} An invite link could not be accepted now; "
                                      "use Add player instead.", ok=False, team=team_id)
    label = common.clean_text(f.get("label"), 64)
    if not label:
        return _rosters_back(request, "Give the player a name so the link can be told apart.",
                             ok=False, team=team_id)
    hint = None
    if (f.get("steam_hint") or "").strip():
        hint, err = reg.steam_or_error(f.get("steam_hint"))
        if err:
            return _rosters_back(request, err, ok=False, team=team_id)
    if any(i["label"] == label for i in reg.pending_invites(team_id)):
        return _rosters_back(request, f"{t['name']} already has an invite waiting for {label}. "
                                      "Its captain can make a new link for it.", ok=False,
                             team=team_id)
    roster_max = reg.terms().roster_max
    full = f"{t['name']} has no free seat ({roster_max} max, pending invites included)."
    if reg.roster_used(team_id) >= roster_max:
        return _rosters_back(request, full, ok=False, team=team_id)
    is_sub = 1 if f.get("is_sub") else 0
    raw, digest = reg.new_token()
    db.execute_all([
        reg.team_row_lock(team_id),
        ("INSERT INTO lan_invites (edition, team_id, token_hash, label, steam_hint, is_sub, "
         "created_by, sent_at) "
         "SELECT edition, id, %s, %s, %s, %s, %s, NOW() FROM lan_teams "
         f"WHERE id=%s AND edition=%s AND {reg.ROSTER_HAS_ROOM}",
         (digest, label, hint, is_sub, request.session.get(auth.SESSION_ID), team_id,
          settings.edition, *reg.roster_room_params(team_id))),
        admin_audit.guarded_stmt_request(
            request, "team_invite", f"team:{team_id}", None,
            f"{label} on {t['name']}{' as a substitute' if is_sub else ''}",
            table="lan_invites", where="token_hash=%s", where_params=(digest,)),
    ])
    if not db.query_one("SELECT id FROM lan_invites WHERE token_hash=%s", (digest,)):
        return _rosters_back(request, full, ok=False, team=team_id)
    return _rosters_back(request, f"Invite link for {label} on {t['name']}. Send it to them now: "
                                  "it is shown only this once.", team=team_id,
                         link=str(request.url_for("invite_page", token=raw)))


@router.post("/admin/player/sub", name="admin_player_sub")
async def player_sub(request: Request):
    """Set or clear a player's substitute mark. The form says which, so a stale
    page or a second click cannot flip it back."""
    auth.require_admin(request)
    f = await request.form()
    pid = parse.as_int(f.get("player_id"))
    want = parse.as_int(f.get("sub"))
    if pid is None or want not in (0, 1):
        raise HTTPException(400, "A player id and sub=0 or sub=1 are required.")
    p = db.query_one(
        "SELECT p.display_name, p.team_id, p.is_captain, p.is_sub, t.name AS team_name "
        "FROM lan_players p JOIN lan_teams t ON t.id = p.team_id AND t.edition = p.edition "
        "WHERE p.id=%s AND p.edition=%s", (pid, settings.edition))
    if p is None:
        return _rosters_back(request, "That player is not on a roster in this edition.", ok=False)
    name = p["display_name"] or "?"
    role = "a substitute" if want else "a starter"
    if p["is_captain"] and want:
        return _rosters_back(request, f"{name} is the captain of {p['team_name']}, and a captain "
                                      "cannot also be a substitute.", ok=False, team=p["team_id"])
    if int(p["is_sub"] or 0) == want:
        return _rosters_back(request, f"{name} is already {role}.", ok=False, team=p["team_id"])
    done = ("id=%s AND edition=%s AND is_sub=%s", (pid, settings.edition, want))
    db.execute_all([
        ("UPDATE lan_players SET is_sub=%s WHERE id=%s AND edition=%s AND is_sub=%s "
         "AND (is_captain=0 OR %s=0)", (want, pid, settings.edition, 1 - want, want)),
        admin_audit.guarded_stmt_request(
            request, "player_sub", f"player:{pid}", "substitute" if not want else "starter",
            "substitute" if want else "starter", table="lan_players", where=done[0],
            where_params=done[1]),
    ])
    return _rosters_back(request, f"{name} on {p['team_name']} is now {role}.",
                         team=p["team_id"])


@router.post("/admin/player/captain", name="admin_player_captain")
async def player_captain(request: Request):
    auth.require_admin(request)
    f = await request.form()
    team_id = parse.as_int(f.get("team_id"))
    pid = parse.as_int(f.get("player_id"))
    if team_id is None or pid is None:
        raise HTTPException(400, "A team id and a player id are required.")
    # Off-team or missing player: the clear-then-set pair would have stripped the
    # team's captain and set the badge on somebody else's roster row.
    prior = db.query_one(
        "SELECT display_name, is_captain FROM lan_players WHERE id=%s AND team_id=%s "
        "AND edition=%s", (pid, team_id, settings.edition))
    if prior is None:
        return _rosters_back(request, "That player is not on that team. Nothing changed.", ok=False,
                             team=team_id)
    if prior["is_captain"]:
        return _rosters_back(request, f"{prior['display_name']} is already the captain.", team=team_id)
    outgoing = db.query_one(
        "SELECT display_name FROM lan_players WHERE team_id=%s AND edition=%s AND is_captain=1",
        (team_id, settings.edition))
    db.execute_all([
        ("UPDATE lan_players SET is_captain=0 WHERE team_id=%s AND edition=%s",
         (team_id, settings.edition)),
        ("UPDATE lan_players SET is_captain=1 WHERE id=%s AND edition=%s",
         (pid, settings.edition)),
        admin_audit.stmt_request(request, "player_captain", f"team:{team_id}",
                                 outgoing["display_name"] if outgoing else None,
                                 prior["display_name"]),
    ])
    was = f", in place of {outgoing['display_name']}" if outgoing else ""
    return _rosters_back(request, f"{prior['display_name']} is now the captain{was}.", team=team_id)


@router.get("/admin/captain-dms", name="admin_captain_dms")
def captain_dms(request: Request):
    auth.require_admin(request)
    rep = captain_reach.report()
    rows = rep["rows"]
    ctx = common.base_ctx(request, "admin")
    names = {str(r["discord_id"]): r for r in rows or [] if r.get("discord_id")}
    failed = [dict(f, captain=names.get(str(f["discord_id"])))
              for f in (notify.recent_failures() if rep["configured"] else [])]
    ctx.update(
        failed=failed,
        post_failed=notify.recent_post_failures(),
        configured=rep["configured"],
        roster_failed=rep["configured"] and rows is None,
        problems=[r for r in rows or [] if r["status"] != captain_reach.REACHABLE],
        reachable=sum(1 for r in rows or [] if r["status"] == captain_reach.REACHABLE),
        checked_ago=None if rep["checked_at"] is None else int(time.time() - rep["checked_at"]),
        min_refresh=captain_reach.MIN_REFRESH,
        when=admin_registration_view.when,
    )
    return templates.TemplateResponse(request, "admin_captain_dms.html", ctx)


@router.post("/admin/captain-dms/refresh", name="admin_captain_dms_refresh")
def captain_dms_refresh(request: Request):
    auth.require_admin(request)
    captain_reach.report(force=True)
    return RedirectResponse(request.url_for("admin_captain_dms"), status_code=303)
