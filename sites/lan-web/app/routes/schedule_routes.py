"""Group-stage schedule: template view, result reporting, live standings."""
import json

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import admin_audit, auth, bracket, common, db, event_field, event_format, forfeits, notify, parse, result_flags, seeding, servers, standings, stations
from .. import next_match, team_matches, weekend
from .. import schedule as sched
from ..config import edition
from ..templating import templates

router = APIRouter()
# Well past any real score and inside the INT column.
SCORE_MAX = 9999
# A group match is scored in flag captures; past this it is more likely a slipped key.
SCORE_ASK = 30
SCHEDULE_RESULT = "schedule_result"


def _schedule_back(request: Request, text: str, ok: bool = True,
                   rnd: int | None = None) -> RedirectResponse:
    """Back to /schedule with one result line for staff, at the round acted on."""
    request.session[SCHEDULE_RESULT] = {"text": text[:600], "ok": bool(ok)}
    anchor = f"#round-{rnd}" if rnd is not None else ""
    return RedirectResponse(str(request.url_for("schedule")) + anchor, status_code=303)


def _round_of(match_id: int) -> int | None:
    row = db.query_one("SELECT round FROM lan_schedule WHERE id=%s AND edition=%s",
                       (match_id, edition()))
    return row.get("round") if row else None


def _stands(match_id: int) -> str:
    """'Alpha 5–2 Bravo' as the match stands now, or '' when it cannot be read."""
    try:
        return result_flags.stands("schedule", match_id)
    except Exception:
        return ""  # the result is saved; a failed read must not say otherwise


@router.get("/schedule", name="schedule")
def schedule_page(request: Request):
    return _schedule_view(request)


def _ask_about_score(match_id: int, row: dict, sa: int, sb: int) -> str:
    """The question a score needs before it is saved, or ''."""
    if max(sa, sb) <= SCORE_ASK and not forfeits.is_forfeit(row):
        return ""
    m = next((x for x in sched.get_matches() if x["id"] == match_id), None)
    if m is None:
        return ""
    ask = []
    if forfeits.is_forfeit(m):
        kind = forfeits.label(m, m["id"], forfeits.kinds("schedule")).lower()
        winner = m["a_name"] if m["winner_team_id"] == m["team_a_id"] else m["b_name"]
        ask.append(f"This match is recorded as a {kind} win for {winner}. "
                   f"Replace it with a played score of {sa}–{sb}?")
    high = [str(x) for x in (sa, sb) if x > SCORE_ASK]
    if high:
        ask.append(f"You typed {' and '.join(high)}, which is high for one match. "
                   f"Is {m['a_name']} {sa}, {m['b_name']} {sb} right?")
    return " ".join(ask)


def _schedule_view(request: Request, echo: dict | None = None, code: int = 200,
                   ask: dict | None = None):
    """The schedule page; `echo` puts a refused form back with what was typed and why."""
    ctx = common.base_ctx(request, "schedule")
    held = common.held_page(request, ctx, "Schedule", "The schedule", tab="schedule")
    if held:
        return held
    matches = sched.get_matches()
    known = forfeits.kinds("schedule") if any(forfeits.is_forfeit(m) for m in matches) else {}
    for m in matches:
        m["forfeit"] = forfeits.label(m, m["id"], known)
    cond, params = event_field.where()
    teams = db.query_all(f"SELECT id, name, tag, seed FROM lan_teams WHERE {cond}",
                         params) if matches else []
    ident = ctx["ident"]
    n = sched.team_count() or 10
    field = n if sched.field_ok(n) else 10
    plan = sched.slot_plan()
    timetable = sched.timetable_days(plan)
    rounds = sched.rounds_with_teams()            # seed-slot template fallback
    ctx.update(
        matches=matches,
        rounds=rounds,
        timetable=sched.display_timetable(plan),
        timetable_days=timetable,
        timetable_zone=_timetable_zone(timetable),
        playoff_day=getattr(_edition_days(), "playoffs", None),
        format_form=_format_form() if ctx["is_admin"] else None,
        round_times=sched.round_times(plan=plan),
        round_day_names=_round_day_names(),
        round_event_days=_round_event_days(),
        format_misfit=event_format.misfit(_edition_days()) if ctx["is_admin"] else "",
        stranded_round_days=sched.stranded_round_days() if ctx["is_admin"] else [],
        event_days=_event_days(),
        result=request.session.pop(SCHEDULE_RESULT, None) if ctx["is_admin"] else None,
        round_states=weekend.round_states(matches, weekend.group_day(),
                                          dates=weekend.round_dates(matches)),
        weekend=weekend.stages(ctx["is_admin"], matches),
        comp_maps=sched.map_pool(),
        n_rounds=len(rounds),
        server_choices=stations.Choices() if ctx["is_admin"] else None,
        seeds_moved=bracket.seeds_moved_quietly() if ctx["is_admin"] else None,
        no_server={m["round"] for m in matches if servers.without_server(servers.GROUP, [m])}
        if ctx["is_admin"] else set(),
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
        flag_only=result_flags.closed_to("schedule", [dict(m, ref=m["id"]) for m in matches], ident),
        preview=seeding.get_setting("preview_banner") == "1",
        # A reload would drop the refused form's typed values.
        auto_refresh=None if echo or ask else 60,
        echo=echo,
        ask=ask,
        next_match=next_match.for_ident(ident, ctx["is_admin"], ctx["schedule_drawn"]),
        result_notices=result_flags.notices("schedule", [
            dict(m, ref=m["id"], label=f"Round {m['round']}") for m in matches], ident),
    )
    return templates.TemplateResponse(request, "schedule.html", ctx, status_code=code)




def _format_form() -> dict | None:
    """What the staff weekend-format form shows: the values in force, and each
    event day's first start. None when the edition has no dates."""
    from .. import ics
    try:
        d = ics.days()
    except Exception:
        d = None
    fmt = event_format.for_edition()
    starts = dict(fmt.day_starts)
    days = []
    if d is not None:
        for day in (*d.before, d.group):
            off = (day - d.group).days
            at = starts.get(off)
            days.append({"off": off, "name": f"{day:%A}",
                         "start": f"{at // 60:02d}:{at % 60:02d}" if at is not None else ""})
    return {"rounds": sched.planned_rounds(), "slot": fmt.slot_minutes, "days": days,
            "rounds_max": event_format.ROUNDS_MAX}


def _edition_days():
    from .. import ics
    try:
        return ics.days()
    except Exception:
        return None


def _timetable_zone(timetable) -> str:
    """The venue's zone on the timetable's dates; '' until the edition has dates."""
    zones = [team_matches.zone_at(day, sched.parse_clock(rows[0][0].split(" – ")[0]))
             for day, rows in timetable if day]
    return "/".join(dict.fromkeys(z for z in zones if z))


def _event_days() -> list:
    """The days a group round may be put on, earliest first; empty with one day or none."""
    d = _edition_days()
    return [*d.before, d.group] if d and d.before else []


def _round_event_days() -> dict:
    """Round -> the event day the format or staff put it on; {} until the edition has dates."""
    d = _edition_days()
    if d is None:
        return {}
    chosen = sched.round_days(d)
    return {r: chosen.get(r, d.group) for r in sched.round_times(plan=sched.slot_plan())}


def _round_day_names() -> dict[int, str]:
    """Round -> the weekday it starts on, but only when some round leaves the group day."""
    d = _edition_days()
    times = sched.round_times(plan=sched.slot_plan())
    starts = {r: sched.played_on(day, times.get(r)) for r, day in _round_event_days().items()}
    if d is None or set(starts.values()) <= {d.group}:
        return {}
    return {r: f"{day:%A}" for r, day in starts.items()}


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
    sa = parse.bounded(form.get("score_a"), 0, SCORE_MAX)
    sb = parse.bounded(form.get("score_b"), 0, SCORE_MAX)
    if match_id is None:
        raise HTTPException(400, "Match id required.")
    echo = {"form": f"report:{match_id}", "score_a": common.typed(form.get("score_a")),
            "score_b": common.typed(form.get("score_b"))}
    if sa is None or sb is None:
        return _schedule_view(request, dict(
            echo, error=f"Enter both scores as whole numbers from 0 to {SCORE_MAX}."), 400)
    m = db.query_one("SELECT team_a_id, team_b_id, score_a, score_b, winner_team_id, status, round "
                     "FROM lan_schedule WHERE id=%s AND edition=%s", (match_id, edition()))
    if not m:
        raise HTTPException(404, "No such match.")
    can = staff or (
        ident["is_captain"] and ident["team_id"] in (m["team_a_id"], m["team_b_id"])
    )
    if not can:
        raise HTTPException(403, "Only a captain of one of the two teams (or staff) may report.")
    rnd = m.get("round")
    if staff and m["status"] == "final" and (m["score_a"], m["score_b"]) == (sa, sb):
        return _schedule_back(request, f"Nothing changed: that score was already {sa}–{sb}.", rnd=rnd)
    # A score that will be refused anyway goes straight to its refusal.
    if sa != sb and not form.get("confirmed") and (staff or (
            not sched.results_locked()
            and result_flags.may_report("schedule", match_id, m, sa, sb, ident["discord_id"]))):
        question = _ask_about_score(match_id, m, sa, sb)
        if question:
            return _schedule_view(request, echo, 409, ask=common.ask(
                question, "Yes, save this score", request.url_for("report_result"),
                f"{request.url_for('schedule')}", dict(form)))
    try:
        reporter = request.session.get(auth.SESSION_ID) if staff else ident["discord_id"]
        sched.report_result(match_id, sa, sb, reporter,
                            staff_request=request if staff else None)
        if not staff and result_flags.beaten_to_it("schedule", match_id, reporter):
            raise result_flags.AlreadyReported(result_flags.REPORTED)
    except sched.ResultsLocked as e:
        raise HTTPException(403, str(e))
    except result_flags.AlreadyReported as e:
        return _schedule_view(request, {"form": "", "error": str(e)}, 409)
    except ValueError as e:
        return _schedule_view(request, dict(echo, error=str(e)), 400)
    if staff:
        where = f"Round {rnd}: " if rnd is not None else ""
        return _schedule_back(request, f"Saved. {where}{_stands(match_id) or f'{sa}–{sb}'}.", rnd=rnd)
    # The score is final on this captain's word, so the other one is told.
    other = m["team_b_id"] if ident["team_id"] == m["team_a_id"] else m["team_a_id"]
    await run_in_threadpool(result_flags.tell_other_captain, "schedule", match_id, other,
                            sa, sb, common.discord_url(request, "schedule"))
    anchor = f"#round-{rnd}" if rnd is not None else ""
    return RedirectResponse(f"{request.url_for('schedule')}{anchor}", status_code=303)


@router.post("/admin/schedule/forfeit", name="schedule_forfeit")
async def schedule_forfeit(request: Request):
    """Staff: record a group match as a forfeit or a no-show."""
    auth.require_admin(request)
    f = await request.form()
    match_id = parse.as_int(f.get("match_id"))
    if match_id is None:
        raise HTTPException(400, "Which match? Reload the schedule and try again.")
    try:
        sched.record_forfeit(match_id, (f.get("winner") or "").strip(),
                             (f.get("kind") or "").strip(), request)
    except ValueError as e:
        raise HTTPException(400, str(e))
    rnd = _round_of(match_id)
    return _schedule_back(request, f"Saved. Round {rnd}: {_stands(match_id) or 'not played'}.", rnd=rnd)


@router.post("/result/flag", name="result_flag")
async def result_flag(request: Request):
    """A captain tells staff a reported score is wrong. The score does not change."""
    ident = auth.require_captain(request)
    f = await request.form()
    scope, ref = (f.get("scope") or "").strip(), (f.get("ref") or "").strip()[:16]
    back = request.url_for("bracket" if scope == "bracket" else "schedule")
    if scope not in result_flags.SCOPES or not ref:
        raise HTTPException(400, "Which result?")
    m = result_flags.match(scope, ref)
    if not m:
        raise HTTPException(404, "No such match.")
    if ident["team_id"] not in (m["team_a_id"], m["team_b_id"]):
        raise HTTPException(403, "Only a captain of one of the two teams may flag this result.")
    problem = ""
    if m["score_a"] is None or m["score_b"] is None:
        problem = "No result has been reported for this match yet."
    elif result_flags.last_reporter(scope, ref) == int(ident["discord_id"]):
        problem = "You reported this result. Report it again to correct it."
    if problem:
        echo = {"form": f"flag:{scope}:{ref}", "error": problem,
                "note": common.typed(f.get("note"), result_flags.NOTE_MAX)}
        if scope == "bracket":
            from .bracket_routes import bracket_view
            return bracket_view(request, echo, 400)
        return _schedule_view(request, echo, 400)
    if any(x["scope"] == scope and str(x["ref"]) == ref and x["team_id"] == ident["team_id"]
           for x in result_flags.open_flags()):
        return RedirectResponse(back, status_code=303)  # already with staff; not a second flag
    note = common.clean_text(f.get("note"), result_flags.NOTE_MAX) or None
    stood = f"{m['score_a']}-{m['score_b']}"
    db.execute_all([
        ("INSERT INTO lan_result_flags (edition, scope, ref, team_id, flagged_by, flagged_name, "
         "score_a, score_b, note) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
         (result_flags.edition(), scope, ref, ident["team_id"], ident["discord_id"],
          ident["display_name"], m["score_a"], m["score_b"], note)),
        admin_audit.stmt(ident["discord_id"], ident["display_name"], "result_flag",
                         f"{scope}:{ref}", stood, note or "flagged as wrong"),
    ])
    await run_in_threadpool(
        notify.staff_alert,
        f"\U0001f6a9 **{notify.md(ident['display_name'])}** ({notify.md(ident['team_name'])}) "
        f"flagged the reported result of {result_flags.label(scope, ref, m)} ({stood}). "
        f"{common.outbound_url(request, 'admin')}")
    return RedirectResponse(back, status_code=303)


@router.post("/admin/result-flag/resolve", name="result_flag_resolve")
async def result_flag_resolve(request: Request):
    """Staff: this flag has been dealt with. Correcting the score is a separate act."""
    actor = auth.require_admin(request)
    f = await request.form()
    flag_id = parse.as_int(f.get("flag_id"))
    if flag_id is None:
        raise HTTPException(400, "A flag id is required.")
    still_open = "id=%s AND resolved_at IS NULL"
    db.execute_all([
        # Before the update, so the guard still sees the flag as open.
        admin_audit.guarded_stmt_request(request, "result_flag_resolve", f"flag:{flag_id}",
                                         "open", "resolved", table="lan_result_flags",
                                         where=still_open, where_params=(flag_id,)),
        ("UPDATE lan_result_flags SET resolved_at=CURRENT_TIMESTAMP, resolved_by=%s "
         f"WHERE {still_open}", (int(actor), flag_id)),
    ])
    common.say(request, "Flag marked as resolved. The score itself was not changed.")
    return RedirectResponse(request.url_for("admin"), status_code=303)


@router.post("/admin/schedule/generate", name="schedule_generate")
def generate(request: Request):
    auth.require_admin(request)
    try:
        sched.materialize_matches(request)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _schedule_back(request, "Group matches generated. They stay staff only until you publish "
                                   "the schedule.")


@router.post("/admin/schedule/set-draw", name="schedule_set_draw")
async def set_draw(request: Request):
    """Pick which searched group draw is active for the field size the panel
    showed. Only records the preference — 'Generate schedule' still has to run
    to materialize it into matches."""
    auth.require_admin(request)
    f = await request.form()
    draw = (f.get("draw") or "").strip()
    if draw not in sched.DRAW_CHOICES:
        raise HTTPException(400, "Unknown draw.")
    n = parse.as_int(f.get("n"))
    n = sched.team_count() if n is None else n
    if not sched.field_ok(n) or draw not in (sched.draw_options(n) or {}):
        raise HTTPException(400, f"No such draw for a {n}-team field at this round count.")
    if any(m["status"] != "pending" or m["score_a"] is not None for m in sched.get_matches()):
        raise HTTPException(400, "Group matches already have results, so the draw cannot change: "
                                 "the Seeds page would describe a draw nobody is playing.")
    admin_audit.setting_change(request, "schedule_set_draw", sched.draw_setting(n), draw)
    drawn = " Matches already generated keep the old one." if sched.matches_exist() else ""
    common.say(request, f"The group draw is now the {draw} one.{drawn}")
    return RedirectResponse(url=request.url_for("seeds"), status_code=303)


@router.post("/admin/schedule/station", name="schedule_set_station")
async def set_station(request: Request):
    auth.require_admin(request)
    f = await request.form()
    match_id = parse.as_int(f.get("match_id"))
    if match_id is None:
        raise HTTPException(400, "Which match? Reload the schedule and try again.")
    try:
        station = stations.picked(f.get("station"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    m = db.query_one(
        "SELECT m.round, m.team_a_id, m.team_b_id, ta.name a_name, tb.name b_name FROM lan_schedule m "
        "JOIN lan_teams ta ON ta.id=m.team_a_id JOIN lan_teams tb ON tb.id=m.team_b_id "
        "WHERE m.id=%s AND m.edition=%s",
        (match_id, edition()),
    )
    taken = servers.refusal(servers.GROUP, match_id, station)
    if taken:
        return _schedule_back(request, taken, ok=False, rnd=m["round"] if m else None)
    if m is None:
        raise HTTPException(404, "No such match.")
    sched.set_station(match_id, station)
    admin_audit.log_request(request, "schedule_station", f"match:{match_id}", None, station)
    if station:  # ping both captains: you're up on Server N
        await run_in_threadpool(servers.call, f"Round {m['round']}", m, station)
    on = f"is on Server {station}" if station else "has no server now"
    return _schedule_back(request, f"Round {m['round']}: {m['a_name']} v {m['b_name']} {on}.",
                          rnd=m["round"])


@router.post("/admin/schedule/round-servers", name="schedule_round_servers")
async def round_servers(request: Request, background: BackgroundTasks):
    """Staff: a server for every match of one round that has none, in match order."""
    auth.require_admin(request)
    rnd = parse.as_int((await request.form()).get("round"))
    refs = [m["id"] for m in sched.get_matches() if m["round"] == rnd]
    if not refs:
        return _schedule_back(request, "There is no such round in this draw.", ok=False)
    given, left = servers.assign_round(servers.GROUP, refs, request)
    background.add_task(servers.call_all, given)
    return _schedule_back(request, *servers.said(given, left, f"Round {rnd}"), rnd=rnd)


@router.post("/admin/schedule/round-map", name="schedule_set_round_map")
async def set_round_map(request: Request):
    auth.require_admin(request)
    f = await request.form()
    rnd = parse.as_int(f.get("round"))
    if rnd is None:
        raise HTTPException(400, "Which round? Reload the schedule and try again.")
    map_name = (f.get("map") or "").strip()[:48] or None
    sched.set_round_map(rnd, map_name)
    admin_audit.log_request(request, "schedule_round_map", f"round:{rnd}", None, map_name)
    return _schedule_back(request, f"Round {rnd} is on {map_name}." if map_name else
                          f"Round {rnd} has no map set.", rnd=rnd)


@router.post("/admin/schedule/round-time", name="schedule_set_round_time")
async def set_round_time(request: Request):
    """Staff: move one group round's start. An empty time puts it back on the
    timetable. Its match times shift with it; with `later` ticked, so do the
    rounds after it that day."""
    auth.require_admin(request)
    f = await request.form()
    rnd = parse.as_int(f.get("round"))
    if rnd is None:
        raise HTTPException(400, "round required")
    base = sched.round_times(plan=sched.slot_plan(), moved=False)
    if rnd not in base:
        return _schedule_back(request, f"There is no Round {rnd} in this draw.", ok=False)
    current = sched.round_starts()
    was = sched.moved_label(base[rnd], current[rnd]) if rnd in current else base[rnd]
    raw = (f.get("start") or "").strip()
    start = sched.parse_clock(raw) if raw else None
    if raw and start is None:
        return _schedule_back(request, f"{raw[:20]!r} is not a time. Type it as 13:30 or "
                                       "1:30 PM.", ok=False, rnd=rnd)
    if start is not None and sched.moved_label(base[rnd], start) == base[rnd]:
        start = None  # the timetable's own time: same as clearing
    starts = dict(current)
    if start is None:
        if rnd not in current:
            return _schedule_back(request, f"Round {rnd} already runs at its timetable time, "
                                           f"{base[rnd]}.", ok=False, rnd=rnd)
        del starts[rnd]
        now, how = base[rnd], " (back on the timetable)"
    else:
        if current.get(rnd) == start:
            return _schedule_back(request, f"Round {rnd} already starts at that time.",
                                  ok=False, rnd=rnd)
        starts[rnd] = start
        now, how = sched.moved_label(base[rnd], start), ""
    labels = {r: sched.moved_label(base[r], current[r]) if r in current else base[r] for r in base}
    after = _later_rounds(rnd, labels)
    logged = [(rnd, was, now)]
    also = ""
    if f.get("later") and after:
        shift = sched.night_minutes(now) - sched.night_minutes(labels[rnd])
        for r in after:
            at = sched.night_minutes(labels[r]) + shift
            # A start is kept as a clock time, so a round pushed off the day has none to keep.
            if not 0 <= at < 24 * 60 + sched.NIGHT_ENDS:
                return _schedule_back(request, f"Nothing was moved: Round {r} would start outside "
                                               "the event day. Move the rounds one at a time.",
                                      ok=False, rnd=rnd)
            new = sched.moved_label(base[r], at % (24 * 60))
            starts.pop(r, None)
            if new != base[r]:
                starts[r] = at % (24 * 60)
            logged.append((r, labels[r], new))
        many = f"Rounds {after[0]} to {after[-1]}" if len(after) > 1 else f"Round {after[0]}"
        also = f" {many} moved by {_minutes(shift)} too."
    else:
        end = sched.label_span(now)[1]
        clash = next((r for r in after if sched.night_minutes(labels[r]) < end), None)
        if clash is not None:
            also = (f" Round {clash} still starts {labels[clash].split(' – ')[0]}, before Round {rnd} "
                    "ends.")
    value = json.dumps({str(k): v for k, v in sorted(starts.items())})
    db.execute_all([
        seeding.set_setting_stmt(sched.round_starts_key(), value),
        *(admin_audit.stmt_request(request, "schedule_round_time", f"round:{r}", old, new)
          for r, old, new in logged),
    ])
    return _schedule_back(request, f"Round {rnd} now runs {now}{how}. Its matches moved with "
                                   f"it.{also} Post the change in News if teams need telling.", rnd=rnd)


def _later_rounds(rnd: int, labels: dict[int, str]) -> list[int]:
    """The rounds that start after `rnd` on its event day, in the order they are played."""
    day_of = _round_event_days()
    at = {r: sched.night_minutes(label) for r, label in labels.items()}
    if at.get(rnd) is None:
        return []
    later = [r for r in labels if at[r] is not None and at[r] > at[rnd]
             and day_of.get(r) == day_of.get(rnd)]
    return sorted(later, key=lambda r: at[r])


def _minutes(shift: int) -> str:
    n = abs(shift)
    return f"{n} minute{'' if n == 1 else 's'} {'later' if shift > 0 else 'earlier'}"


@router.post("/admin/schedule/round-day", name="schedule_set_round_day")
async def set_round_day(request: Request):
    """Staff: put one group round on another event day (a Friday evening, say).
    An empty choice puts it back on the day the edition's format gives it. The
    pick keeps its weekday when the edition's dates move."""
    auth.require_admin(request)
    f = await request.form()
    rnd = parse.as_int(f.get("round"))
    if rnd is None:
        raise HTTPException(400, "round required")
    from .. import ics
    days = ics.days()
    if days is None:
        return _schedule_back(request, "Set the edition's dates first; a round has no day "
                                       "to move to until then.", ok=False, rnd=rnd)
    if rnd not in sched.round_times(plan=sched.slot_plan(), moved=False):
        return _schedule_back(request, f"There is no Round {rnd} in this draw.", ok=False)
    raw = (f.get("day") or "").strip()
    allowed = {d.isoformat(): d for d in (*days.before, days.group)}
    if raw and raw not in allowed:
        return _schedule_back(request, "That is not one of the event's days.", ok=False, rnd=rnd)
    current = sched.round_days(days)
    defaults = sched.default_round_days(days)
    was = current.get(rnd, days.group)
    now = allowed[raw] if raw else defaults.get(rnd, days.group)
    if now == was:
        return _schedule_back(request, f"Round {rnd} already plays on {now:%A}.", ok=False, rnd=rnd)
    picks = {r: d for r, d in sched.staff_round_days(days).items()
             if d in allowed.values() and d != defaults.get(r, days.group)}
    picks.pop(rnd, None)
    if now != defaults.get(rnd, days.group):
        picks[rnd] = now
    value = json.dumps({str(k): sched.stored_pick(v, days) for k, v in sorted(picks.items())})
    db.execute_all([
        seeding.set_setting_stmt(sched.round_days_key(), value),
        admin_audit.stmt_request(request, "schedule_round_day", f"round:{rnd}",
                                 was.isoformat(), now.isoformat()),
    ])
    return _schedule_back(request, f"Round {rnd} now plays on {now:%A}. Set its start time too "
                                   "if it moves off the timetable; post the change in News if "
                                   "teams need telling.", rnd=rnd)


@router.post("/admin/schedule/format", name="schedule_set_format")
async def set_format(request: Request):
    """Staff: the edition's round count, slot length and each day's first start.
    An empty start goes back to the format's own. The round count cannot change
    once matches are generated, since the drawn rounds would no longer match it."""
    from .. import ics
    auth.require_admin(request)
    f = await request.form()
    days = ics.days()
    rounds = parse.bounded(f.get("group_rounds"), 1, event_format.ROUNDS_MAX)
    slot = parse.bounded(f.get("slot_minutes"), 30, 180)
    if rounds is None or slot is None or slot % 15:
        return _schedule_back(request, f"Rounds must be 1 to {event_format.ROUNDS_MAX}, and a slot "
                                       "30 to 180 minutes in steps of 15.", ok=False)
    was = event_format.for_edition()
    if rounds != sched.planned_rounds() and sched.matches_exist():
        return _schedule_back(request, "The group matches are already generated. Clear them "
                                       "before changing the number of rounds.", ok=False)
    starts = {}
    for day in ((*days.before, days.group) if days else ()):
        off = (day - days.group).days
        raw = (f.get(f"start_{off}") or "").strip()
        if not raw:
            continue
        at = sched.parse_clock(raw)
        if at is None:
            return _schedule_back(request, f"{raw[:20]!r} is not a time. Type it as 13:30 or "
                                           "1:30 PM.", ok=False)
        starts[str(off)] = at
    base = event_format.FORMATS.get(edition(), event_format.DEFAULT)
    value = {}
    if rounds != (base.group_rounds or sched.GROUP_ROUNDS):
        value["group_rounds"] = rounds
    if slot != base.slot_minutes:
        value["slot_minutes"] = slot
    own = {str(k): v for k, v in base.day_starts}
    starts = {k: v for k, v in starts.items() if own.get(k) != v}
    if starts:
        value["day_starts"] = starts
    admin_audit.setting_change(request, "schedule_set_format", event_format.setting_name(edition()),
                               json.dumps(value, sort_keys=True))
    now = event_format.for_edition()
    return _schedule_back(request, f"Weekend format: {now.group_rounds or sched.GROUP_ROUNDS} rounds "
                                   f"of {now.slot_minutes} minutes (was {was.group_rounds or sched.GROUP_ROUNDS} "
                                   f"of {was.slot_minutes}). Post the change in News if teams need telling.")
