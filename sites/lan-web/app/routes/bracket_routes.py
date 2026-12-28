"""Sunday bracket: auto-fed view, BO3 series reporting, admin generate."""
import json

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import admin_audit, auth, bracket, common, db, dropped, forfeits, notify, parse, result_flags, seeding, servers, stations
from .. import next_match, weekend
from .. import schedule as sched
from ..config import edition
from ..templating import templates

router = APIRouter()
BRACKET_RESULT = "bracket_result"


def _champ(row):
    if not row or row["status"] != "final" or not row["winner_team_id"]:
        return None
    return row["a_name"] if row["winner_team_id"] == row["team_a_id"] else row["b_name"]


@router.get("/bracket", name="bracket")
def bracket_page(request: Request):
    return bracket_view(request)


def _ask_lost(request: Request, route: str, lost: list[str], form) -> dict:
    return common.ask(
        f"This changes who went through. {common.listed(lost)} will be cleared. Continue?",
        "Save it and clear them" if len(lost) > 1 else "Save it and clear that",
        request.url_for(route), request.url_for("bracket"), dict(form))


def _at(request: Request, mkey: str, form=None) -> RedirectResponse:
    """Back to the bracket at one series: its row in the phone list when the form
    was there, since the tree's box is hidden on a phone."""
    url = str(request.url_for("bracket"))
    if mkey in bracket.BY_KEY:
        url += f"#bkt-{'list-' if form and form.get('seen') == 'list' else ''}{mkey}"
    return RedirectResponse(url, status_code=303)


def _back(request: Request, text: str, ok: bool = True, mkey: str = "", form=None) -> RedirectResponse:
    """_at(), with one result line for staff."""
    request.session[BRACKET_RESULT] = {"ok": bool(ok), "text": text[:600]}
    return _at(request, mkey, form)


def _label(mkey: str) -> str:
    return bracket.BY_KEY.get(mkey, {}).get("label", mkey)


def _standing(mkey: str) -> str:
    """'Alpha 2–0 Bravo' as the series stands now, or '' when it cannot be read."""
    try:
        return result_flags.stands("bracket", mkey)
    except Exception:
        return ""  # the result is saved; a failed read must not say otherwise


def _cleared(lost: list[str]) -> str:
    if not lost:
        return ""
    kept = " The old scores are in the result log." if any("result (" in x for x in lost) else ""
    return (f" {common.listed(lost)} {'were' if len(lost) > 1 else 'was'} cleared, "
            f"because the teams changed.{kept}")


def bracket_view(request: Request, echo: dict | None = None, code: int = 200, ask: dict | None = None):
    """The bracket page; `echo` puts a refused form back with what was typed and why."""
    ctx = common.base_ctx(request, "bracket")
    held = common.held_page(request, ctx, "Playoffs", "The playoff bracket", tab="bracket")
    if held:
        return held
    db_rows = {r["mkey"]: r for r in bracket.get_bracket()}
    # Always draw the full shape for the active team count; overlay DB data where present.
    mats = bracket.active_matches()
    slots = []
    for m in mats:
        r = db_rows.get(m["key"], {})
        slots.append({
            "mkey": m["key"], "label": m["label"], "bracket": m["bracket"], "stage": m["stage"],
            "source_a": m["a"], "source_b": m["b"],
            "a_name": r.get("a_name"), "b_name": r.get("b_name"),
            "team_a_id": r.get("team_a_id"), "team_b_id": r.get("team_b_id"),
            "score_a": r.get("score_a"), "score_b": r.get("score_b"),
            "winner_team_id": r.get("winner_team_id"), "status": r.get("status", "pending"),
            "station": r.get("station"), "map": r.get("map"),
        })
    locked = bracket.locked_series(slots)
    flag_only = result_flags.closed_to("bracket", [dict(s, ref=s["mkey"]) for s in slots], ctx["ident"])
    known = forfeits.kinds("bracket") if any(forfeits.is_forfeit(s) for s in slots) else {}
    for s in slots:
        s["locked"] = s["mkey"] in locked or s["mkey"] in flag_only
        s["forfeit"] = forfeits.label(s, s["mkey"], known)
    by = {s["mkey"]: s for s in slots}

    # playoff seeds → seed chips + the bye/drop "round-1" boxes that make the
    # format a clean 4->2->1 tree the connectors can line up against.
    try:
        rank_map = {int(k): v for k, v in json.loads(seeding.get_setting("playoff_seeds") or "{}").items()}
    except Exception:
        rank_map = {}
    gone = dropped.teams() if auth.is_admin(request) else {}
    teamrows = {t["id"]: t for t in db.query_all(
        "SELECT id, name FROM lan_teams WHERE edition=%s", (edition(),))}
    seed_of = {tid: rank for rank, tid in rank_map.items()}

    # Seeding stays blind on the bracket too: while the seeding poll is open,
    # non-staff see structure only (Seed N), never which team holds which seed —
    # otherwise the locked seeds would leak the poll result during open voting.
    reveal_seeds = auth.is_admin(request) or not seeding.poll_is_open()

    def _comp(slot, side):
        tid = slot["team_%s_id" % side]
        name = slot["%s_name" % side]
        if not name or not reveal_seeds:  # unresolved, or seeding still blind — show the source
            kind, ref = slot["source_%s" % side].split(":")
            label = {"W": "Winner ", "L": "Loser ", "seed": "Seed "}[kind] + ref
            return {"name": label, "seed": None, "score": None, "win": False, "tbd": True,
                    "team_id": None}
        return {"name": name, "seed": seed_of.get(tid), "score": slot["score_%s" % side],
                "win": slot["winner_team_id"] == tid, "tbd": False, "team_id": tid, "dropped": tid in gone}

    meta = bracket.active_by_key()
    try:
        from .. import ics
        event_days = ics.days()
    except Exception:
        event_days = None

    def _when(mkey):
        """The allotted start, with its weekday when it is not the playoff day."""
        clock = bracket.match_time(mkey)
        day = bracket.match_day(mkey, event_days) if clock else None
        return f"{day:%A} {clock}" if day and day != event_days.playoffs else clock

    def _on(mkey):
        """The start with its weekday always named, for the phone list, which has no day head."""
        clock = bracket.match_time(mkey)
        day = bracket.match_day(mkey, event_days) if clock else None
        return f"{day:%A} {clock}" if day else clock

    def _match(mkey):
        s = by[mkey]
        return {"top": _comp(s, "a"), "bottom": _comp(s, "b"), "slot": s,
                "best_of": meta[mkey]["best_of"],
                "label": meta[mkey]["label"],
                "time": _when(mkey), "map": s.get("map")}

    # Group the active layout's matches by stage so the championship and
    # consolation render the same regardless of team count.
    by_stage: dict[str, list[str]] = {}
    for m in mats:
        by_stage.setdefault(m["stage"], []).append(m["key"])

    def _round(title, keys):
        ms = [_match(k) for k in keys]
        return {"title": title, "time": ms[0]["time"] if ms else None,
                "bo": ms[0]["best_of"] if ms else 3, "matches": ms}

    # Championship — single elim, rendered as ONE bracket: a Play-in column
    # aligned to the first-round rows it feeds, then a clean merge tree.
    playin = [_match(k) for k in by_stage.get("PI", [])]
    pi_by_key = {k: _match(k) for k in by_stage.get("PI", [])}
    main_stages = [st for st in dict.fromkeys(m["stage"] for m in mats if m["bracket"] == "upper")
                   if st != "PI"]
    # For each first-round match, the play-in matches feeding it (via "W:PIx") —
    # none, one, or both sides once the Play-in outnumbers the byes. Same-index
    # alignment lets a straight connector line up the PI boxes with their row.
    playin_cells, first_matches = [], []
    for k in by_stage.get(main_stages[0], []):
        s = by[k]
        feeders = [pi_by_key[s[side].split(":", 1)[1]] for side in ("source_a", "source_b")
                   if s[side].startswith("W:PI")]
        playin_cells.append(feeders)
        mm = _match(k)
        mm["fed"] = bool(feeders)
        first_matches.append(mm)
    n = bracket.active_count()
    cap = stations.capacity()
    first = {"title": bracket.first_round_name(n),
             "time": first_matches[0]["time"] if first_matches else None,
             "bo": first_matches[0]["best_of"] if first_matches else 3, "matches": first_matches}
    upper_rounds = [
        {"title": "Play-in", "bo": playin[0]["best_of"] if playin else 1, "playin": True,
         "cells": playin_cells,
         "time": playin[0]["time"] if playin else None},
        first,
    ] + [_round(bracket.stage_title(st), by_stage[st]) for st in main_stages[1:]]
    # Consolation / lower bracket — parallel, never feeds the championship.
    # Groups (and their depth) come from the active layout; a generated layout
    # also names a tier per group, rendered as one row of columns each.
    groups = bracket.consolation_groups()
    consolation_rounds = [_round(g["title"], g["mkeys"]) for g in groups]
    consolation_tiers = []
    for g, rnd in zip(groups, consolation_rounds):
        if g.get("tier"):
            if not consolation_tiers or consolation_tiers[-1]["title"] != g["tier"]:
                consolation_tiers.append({"title": g["tier"], "rounds": []})
            consolation_tiers[-1]["rounds"].append(rnd)

    def _runner(row):
        if not row or row["status"] != "final" or not row["winner_team_id"]:
            return None
        return row["b_name"] if row["winner_team_id"] == row["team_a_id"] else row["a_name"]

    for r in upper_rounds + consolation_rounds:
        series = playin if r.get("playin") else r["matches"]
        r["when"] = _on(series[0]["slot"]["mkey"]) if series else None
    if auth.is_admin(request):
        for r in upper_rounds + consolation_rounds:
            r["no_server"] = servers.without_server(
                servers.PLAYOFF, [m["slot"] for m in (playin if r.get("playin") else r["matches"])])
    matches = sched.get_matches()
    ident = ctx["ident"]
    byes = bracket.bye_count(n)
    ctx.update(
        generated=bool(db_rows),
        n_teams=n, bye_seeds=byes, playin_lo=byes + 1, playin_hi=n,
        playin=playin,
        playin_bo=playin[0]["best_of"] if playin else 1,
        playin_when=playin[0]["time"] if playin and bracket.day_offset(playin[0]["slot"]["mkey"]) else None,
        upper_rounds=upper_rounds,
        consolation_rounds=consolation_rounds,
        consolation_tiers=consolation_tiers,
        hand_layout=bracket.hand_times(n, cap),
        sunday_timetable=bracket.sunday_timetable(n, cap),
        server_choices=stations.Choices() if ctx["is_admin"] else None,
        seeds_moved=bracket.seeds_moved_quietly() if ctx["is_admin"] else None,
        tree_rows=max(4, len(first_matches), len(playin)),
        placement_bo3=any(m["bracket"] == "placement" and m["best_of"] == 3 for m in mats),
        champion=_champ(by.get("F")),
        runner_up=_runner(by.get("F")),
        placements=bracket.placement_order() if db_rows else [],
        group_complete=bool(matches) and all(m["status"] == "final" for m in matches),
        is_admin=auth.is_admin(request),
        # A generated bracket stays staff-only until an admin publishes it.
        schedule_sun_published=seeding.is_published("schedule_sun_published"),
        show_bracket=seeding.reveal_schedule(
            auth.is_admin(request), seeding.is_published("schedule_sun_published")),
        my_team_id=ident["team_id"] if ident else None,
        am_captain=bool(ident and ident["is_captain"]),
        preview=seeding.get_setting("preview_banner") == "1",
        auto_refresh=60,
        next_match=next_match.for_ident(ident, ctx["is_admin"], ctx["schedule_drawn"]),
        weekend=weekend.stages(ctx["is_admin"], matches),
        result_notices=result_flags.notices("bracket", [
            dict(r, ref=k, label=bracket.BY_KEY.get(k, {}).get("label", k))
            for k, r in db_rows.items()], ident),
        echo=echo,
        ask=ask,
        result=request.session.pop(BRACKET_RESULT, None) if ctx["is_admin"] else None,
    )
    if echo or ask:
        ctx["auto_refresh"] = None  # a reload would drop the refused form's typed values
    return templates.TemplateResponse(request, "bracket.html", ctx, status_code=code)


@router.post("/bracket/report", name="bracket_report")
async def report(request: Request):
    # Staff need no roster row: once a later series is played they are the only
    # ones who can correct a series result.
    staff = auth.is_admin(request)
    ident = None if staff else auth.require_login(request)
    form = await request.form()
    mkey = form.get("mkey", "")
    # int() read '1٢3' as 123 and wrote a score nobody typed. as_int takes a
    # plain ASCII digit string or nothing, which also covers the missing key
    # and the negative.
    sa = parse.bounded(form.get("score_a"), 0, 99)
    sb = parse.bounded(form.get("score_b"), 0, 99)
    echo = {"form": f"report:{mkey}", "score_a": common.typed(form.get("score_a")),
            "score_b": common.typed(form.get("score_b"))}
    if sa is None or sb is None:
        return bracket_view(request, dict(echo, error="Enter both series scores as whole numbers."), 400)
    row = db.query_one("SELECT team_a_id, team_b_id FROM lan_bracket WHERE mkey=%s AND edition=%s",
                       (mkey, edition()))
    if not row:
        raise HTTPException(404, "No such bracket match.")
    can = staff or (
        ident["is_captain"] and ident["team_id"] in (row["team_a_id"], row["team_b_id"])
    )
    if not can:
        raise HTTPException(403, "Only a captain of one of the two teams (or staff) may report.")
    try:
        actor = request.session.get(auth.SESSION_ID) if staff else ident["discord_id"]
        lost = bracket.lost_by_report(mkey, sa, sb) if staff else []
        if lost and not form.get("confirmed"):
            return bracket_view(request, echo, 409, ask=_ask_lost(request, "bracket_report", lost, form))
        bracket.report_series(mkey, sa, sb, actor=actor,
                              staff_request=request if staff else None)
        if not staff and result_flags.beaten_to_it("bracket", mkey, actor):
            raise result_flags.AlreadyReported(result_flags.REPORTED)
    except bracket.SeriesLocked as e:
        raise HTTPException(403, str(e))
    except result_flags.AlreadyReported as e:
        return bracket_view(request, {"form": "", "error": str(e)}, 409)
    except ValueError as e:
        return bracket_view(request, dict(echo, error=str(e)), 400)
    dropped.settle_quietly()
    if staff:
        return _back(request, f"Saved {_label(mkey)}: {_standing(mkey) or f'{sa}–{sb}'}.{_cleared(lost)}",
                     mkey=mkey, form=form)
    other = row["team_b_id"] if ident["team_id"] == row["team_a_id"] else row["team_a_id"]
    await run_in_threadpool(result_flags.tell_other_captain, "bracket", mkey, other,
                            sa, sb, common.discord_url(request, "bracket"))
    return _at(request, mkey, form)


@router.post("/admin/bracket/forfeit", name="bracket_forfeit")
async def bracket_forfeit(request: Request):
    """Staff: record a series as a forfeit or a no-show; the winner advances."""
    auth.require_admin(request)
    f = await request.form()
    mkey, winner = (f.get("mkey") or "").strip(), (f.get("winner") or "").strip()
    try:
        lost = bracket.lost_by_forfeit(mkey, winner)
        if lost and not f.get("confirmed"):
            return bracket_view(request, None, 409, ask=_ask_lost(request, "bracket_forfeit", lost, f))
        bracket.record_forfeit(mkey, winner, (f.get("kind") or "").strip(), request)
    except ValueError as e:
        raise HTTPException(400, str(e))
    dropped.settle_quietly()
    return _back(request, f"Saved {_label(mkey)}: {_standing(mkey) or 'not played'}.{_cleared(lost)}",
                 mkey=mkey)


def _drawn(request: Request) -> RedirectResponse:
    """After a draw: a dropped team kept its seed, so its series are forfeited now."""
    gone = dropped.settle()
    if gone:
        names = {r["id"]: r["name"] for r in db.query_all(
            "SELECT id, name FROM lan_teams WHERE edition=%s", (edition(),))}
        text = ", ".join(f"{names.get(t, 'a dropped team')} ({n} series)" for t, n in gone.items())
        request.session[BRACKET_RESULT] = {"ok": True, "text": (
            f"Bracket drawn. Forfeited for dropped teams: {text}.")[:300]}
    else:
        request.session[BRACKET_RESULT] = {"ok": True, "text": (
            "Bracket drawn from the group standings.")}
    return RedirectResponse(url=request.url_for("bracket"), status_code=303)


@router.post("/admin/bracket/generate", name="bracket_generate")
def generate(request: Request):
    auth.require_admin(request)
    try:
        bracket.generate_bracket(request)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _drawn(request)


@router.post("/admin/bracket/regenerate", name="bracket_regenerate")
def regenerate(request: Request):
    """Re-run generation after a Saturday result correction — refuses once any
    series has a reported result (regenerating replaces this edition's bracket)."""
    auth.require_admin(request)
    try:
        bracket.regenerate_bracket(request)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _drawn(request)


@router.post("/admin/bracket/station", name="bracket_set_station")
async def set_station(request: Request):
    auth.require_admin(request)
    f = await request.form()
    mkey = f.get("mkey", "")
    if not db.query_one("SELECT 1 FROM lan_bracket WHERE mkey=%s AND edition=%s",
                        (mkey, edition())):
        raise HTTPException(404, "No such bracket match.")
    try:
        station = stations.picked(f.get("station"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    taken = servers.refusal(servers.PLAYOFF, mkey, station)
    if taken:
        return _back(request, taken, ok=False, mkey=mkey)
    bracket.set_station(mkey, station)
    admin_audit.log_request(request, "bracket_station", f"bracket:{mkey}", None, station)
    row = None
    if station:
        row = db.query_one(
            "SELECT b.team_a_id, b.team_b_id, ta.name a_name, tb.name b_name FROM lan_bracket b "
            "LEFT JOIN lan_teams ta ON ta.id=b.team_a_id LEFT JOIN lan_teams tb ON tb.id=b.team_b_id "
            "WHERE b.mkey=%s AND b.edition=%s",
            (mkey, edition()),
        )
        if row and row["team_a_id"] and row["team_b_id"]:
            await run_in_threadpool(servers.call, bracket.BY_KEY.get(mkey, {}).get("label", mkey),
                                    row, station)
    names = f" ({row['a_name']} v {row['b_name']})" if row and row["a_name"] and row["b_name"] else ""
    return _back(request, f"{_label(mkey)}{names} is on Server {station}." if station else
                 f"{_label(mkey)} has no server now.", mkey=mkey)


@router.post("/admin/bracket/round-servers", name="bracket_round_servers")
async def round_servers(request: Request, background: BackgroundTasks):
    """Staff: a server for every listed series that has both teams and no server."""
    auth.require_admin(request)
    f = await request.form()
    refs = (f.get("mkeys") or "").split(",")
    given, left = servers.assign_round(servers.PLAYOFF, refs, request)
    text, ok = servers.said(given, left, "This round")
    request.session[BRACKET_RESULT] = {"ok": ok, "text": text[:600]}
    background.add_task(servers.call_all, given)
    return RedirectResponse(url=request.url_for("bracket"), status_code=303)
