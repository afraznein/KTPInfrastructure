"""Saturday schedule: template view, result reporting, live standings."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import admin_audit, auth, bracket, common, db, event_field, notify, parse, seeding, standings, stations
from .. import schedule as sched
from ..templating import templates

router = APIRouter()


@router.get("/schedule", name="schedule")
def schedule_page(request: Request):
    ctx = common.base_ctx(request, "schedule")
    held = common.held_page(request, ctx, "Saturday Group Stage", "The group stage")
    if held:
        return held
    matches = sched.get_matches()
    cond, params = event_field.where()
    teams = db.query_all(f"SELECT id, name, tag, seed FROM lan_teams WHERE {cond}",
                         params) if matches else []
    ident = ctx["ident"]
    n = sched.team_count() or 10
    field = n if sched.field_ok(n) else 10
    plan = sched.slot_plan()
    rounds = sched.rounds_with_teams()            # seed-slot template fallback
    ctx.update(
        matches=matches,
        rounds=rounds,
        timetable=sched.saturday_timetable(plan=plan),
        round_times=sched.round_times(plan=plan),
        comp_maps=sched.COMP_MAPS,
        n_rounds=len(rounds),
        station_count=stations.match_capacity(),
        first_round=bracket.first_round_name(field),
        n_teams=n, bye_seeds=bracket.bye_count(field), fmt=bracket.format_facts(field),
        seeds_locked=sched.seeds_locked(),
        standings=standings.compute_standings(teams, matches) if matches else [],
        is_admin=auth.is_admin(request),
        # Generated matches/standings stay staff-only until an admin publishes.
        schedule_sat_published=seeding.is_published("schedule_sat_published"),
        show_schedule=seeding.reveal_schedule(
            auth.is_admin(request), seeding.is_published("schedule_sat_published")),
        results_locked=bool(matches) and bracket.bracket_exists(),
        my_team_id=ident["team_id"] if ident else None,
        am_captain=bool(ident and ident["is_captain"]),
        preview=seeding.get_setting("preview_banner") == "1",
        auto_refresh=60,
    )
    return templates.TemplateResponse(request, "schedule.html", ctx)


@router.post("/schedule/report", name="report_result")
async def report(request: Request):
    # Staff need no roster row: after the bracket is drawn they are the only
    # ones who can correct a group result.
    staff = auth.is_admin(request)
    ident = None if staff else auth.require_login(request)
    form = await request.form()
    # as_int takes digits only, so a negative score is rejected here rather than
    # by a separate check.
    match_id = parse.as_int(form.get("match_id"))
    sa = parse.as_int(form.get("score_a"))
    sb = parse.as_int(form.get("score_b"))
    if match_id is None or sa is None or sb is None:
        raise HTTPException(400, "Match id and both scores required, as non-negative numbers.")
    m = db.query_one("SELECT team_a_id, team_b_id FROM lan_schedule WHERE id=%s", (match_id,))
    if not m:
        raise HTTPException(404, "No such match.")
    can = staff or (
        ident["is_captain"] and ident["team_id"] in (m["team_a_id"], m["team_b_id"])
    )
    if not can:
        raise HTTPException(403, "Only a captain of one of the two teams (or staff) may report.")
    try:
        reporter = request.session.get(auth.SESSION_ID) if staff else ident["discord_id"]
        sched.report_result(match_id, sa, sb, reporter,
                            staff_request=request if staff else None)
    except sched.ResultsLocked as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RedirectResponse(url=request.url_for("schedule"), status_code=303)


@router.post("/admin/schedule/generate", name="schedule_generate")
def generate(request: Request):
    auth.require_admin(request)
    try:
        sched.materialize_matches()
    except ValueError as e:
        raise HTTPException(400, str(e))
    admin_audit.log_request(request, "schedule_generate", "schedule")
    return RedirectResponse(url=request.url_for("schedule"), status_code=303)


@router.post("/admin/schedule/set-draw", name="schedule_set_draw")
async def set_draw(request: Request):
    """Pick which 10-team group draw is active. Only records the preference —
    'Generate schedule' still has to run to materialize it into matches."""
    auth.require_admin(request)
    f = await request.form()
    draw = (f.get("draw") or "").strip()
    if draw not in sched.DRAW_CHOICES:
        raise HTTPException(400, "Unknown draw.")
    admin_audit.setting_change(request, "schedule_set_draw", "active_draw", draw)
    return RedirectResponse(url=request.url_for("seeds"), status_code=303)


@router.post("/admin/schedule/station", name="schedule_set_station")
async def set_station(request: Request):
    auth.require_admin(request)
    f = await request.form()
    match_id = parse.as_int(f.get("match_id"))
    if match_id is None:
        raise HTTPException(400, "match id required")
    station = parse.bounded(f.get("station"), 1, stations.match_capacity())
    sched.set_station(match_id, station)
    admin_audit.log_request(request, "schedule_station", f"match:{match_id}", None, station)
    if station:  # ping both captains: you're up on Server N
        m = db.query_one(
            "SELECT m.round, m.team_a_id, m.team_b_id, ta.name a, tb.name b FROM lan_schedule m "
            "JOIN lan_teams ta ON ta.id=m.team_a_id JOIN lan_teams tb ON tb.id=m.team_b_id WHERE m.id=%s",
            (match_id,),
        )
        if m:
            # notify_captains does blocking urllib I/O — keep it off the event loop.
            await run_in_threadpool(
                notify.notify_captains,
                [m["team_a_id"], m["team_b_id"]],
                f"\U0001f3ae You're up — Round {m['round']}: **{m['a']}** vs **{m['b']}** on **Server {station}**. Report to your station.",
            )
    return RedirectResponse(url=request.url_for("schedule"), status_code=303)


@router.post("/admin/schedule/round-map", name="schedule_set_round_map")
async def set_round_map(request: Request):
    auth.require_admin(request)
    f = await request.form()
    rnd = parse.as_int(f.get("round"))
    if rnd is None:
        raise HTTPException(400, "round required")
    map_name = (f.get("map") or "").strip()[:48] or None
    sched.set_round_map(rnd, map_name)
    admin_audit.log_request(request, "schedule_round_map", f"round:{rnd}", None, map_name)
    return RedirectResponse(url=request.url_for("schedule"), status_code=303)
