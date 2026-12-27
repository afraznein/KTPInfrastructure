"""Captain seeding poll + public results + admin controls."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import admin_audit, auth, common, config, db, event_field, notify, parse, seeding
from .. import schedule as sched
from ..registration import min_roster
from ..templating import templates

router = APIRouter()


def _teams_by_id() -> dict[int, dict]:
    """The teams being seeded: public ones only, as a pending registration gets no seed."""
    cond, params = event_field.seedable()
    return {t["id"]: t for t in db.query_all(
        f"SELECT id, name, tag, seed FROM lan_teams WHERE {cond} ORDER BY name", params)}


def _require_seeded_team(teams: dict, ident: dict):
    if ident["team_id"] not in teams:
        raise HTTPException(403, "Your team is not in the seeding poll yet: it needs staff approval "
                                 f"and at least {min_roster()} players.")


def _ballot_page(request: Request, ident: dict, teams: dict, current: dict,
                 error: str = "", code: int = 200):
    others = [t for t in teams.values() if t["id"] != ident["team_id"]]
    ctx = common.base_ctx(request, "seeds")
    ctx.update(
        my_team=teams.get(ident["team_id"]),
        others=others,
        current=current,
        n=len(others),
        poll_open=seeding.poll_is_open(),
        error=error,
    )
    return templates.TemplateResponse(request, "poll.html", ctx, status_code=code)


def ballot_problem(ranks: dict[int, int], others: list[int]) -> str:
    """What is wrong with a ballot, in the captain's terms, or "" when it is a clean 1..N."""
    n = len(others)
    used: dict[int, int] = {}
    for tid in others:
        if tid in ranks:
            used[ranks[tid]] = used.get(ranks[tid], 0) + 1
    twice = sorted(r for r, k in used.items() if k > 1)
    if twice:
        return (f"Rank {twice[0]} is used more than once. Use each rank 1-{n} exactly once; "
                "your other choices are kept below.")
    if any(tid not in ranks for tid in others) or set(ranks) - set(others):
        return f"Give every team a rank from 1 to {n}; your other choices are kept below."
    if sorted(ranks.values()) != list(range(1, n + 1)):
        return f"Use each rank 1-{n} exactly once; your other choices are kept below."
    return ""


@router.get("/poll", name="poll")
def poll_form(request: Request):
    ident = auth.require_captain(request)
    teams = _teams_by_id()
    _require_seeded_team(teams, ident)
    return _ballot_page(request, ident, teams, seeding.get_team_ballot(ident["team_id"]))


@router.post("/poll")
async def poll_submit(request: Request):
    ident = auth.require_captain(request)
    if not seeding.poll_is_open():
        raise HTTPException(403, "The seeding poll is closed.")
    form = await request.form()
    ranks = {}
    for k, v in form.items():
        if k.startswith("rank_") and v:
            tid, rank = parse.as_int(k[5:]), parse.as_int(v)
            if tid is None or rank is None:
                raise HTTPException(400, "Rank every other team exactly once, 1..N with no repeats.")
            ranks[tid] = rank
    teams = _teams_by_id()
    _require_seeded_team(teams, ident)
    others = [tid for tid in teams if tid != ident["team_id"]]
    if problem := ballot_problem(ranks, others):
        # Re-show the ballot as typed: one duplicate should not cost the other choices.
        return _ballot_page(request, ident, teams, ranks, error=problem, code=400)
    seeding.save_ballot(ident["team_id"], ranks, submitted_by=ident["discord_id"])
    return RedirectResponse(url=request.url_for("seeds"), status_code=303)


@router.get("/seeds", name="seeds")
def seeds_page(request: Request):
    return _seeds_view(request)


def _seeds_view(request: Request, code: int = 200, **extra):
    teams = _teams_by_id()
    all_ballots = seeding.get_all_ballots()
    poll_open = seeding.poll_is_open()
    published = seeding.is_published("seeding_results_published")
    ident = auth.current_identity(request)
    # Blind poll: standings and ballots stay hidden while voting is open from
    # anyone on a competing team — staff-captains included — so no one peeks
    # before their team votes. After it closes they stay staff-only until an
    # admin publishes the result.
    show_results = seeding.reveal_poll_results(
        auth.is_admin(request), poll_open, published, viewer_on_team=bool(ident and ident["team_id"]))
    # While the vote is open the count is what staff watch; the locked seeds are the
    # ones the draw uses, so from then on they are the table, whoever chose them.
    seeds_locked = sched.seeds_locked()
    locked = seeding.locked_table(sched.seed_map(), all_ballots) \
        if show_results and seeds_locked and not poll_open else None
    if show_results and all_ballots:
        standing, score, weight = seeding.compute_seeds(all_ballots, list(teams.keys()))
    else:
        standing, score, weight = [], {}, {}
    ctx = common.base_ctx(request, "seeds")
    # The vote comes before the draw, so the page opens with the poll, not with the schedule.
    if not (poll_open or all_ballots or published):
        held = common.held_page(request, ctx, "Seeding", "The seeding vote", note=common.VOTE_NOT_OPEN)
        if held:
            return held
    ctx.update(
        teams=teams,
        standing=standing,
        score=score,
        ballots=all_ballots if show_results else {},
        submitted=sorted(all_ballots.keys()) if show_results else [],
        submitted_count=len(all_ballots),
        poll_open=poll_open,
        show_results=show_results,
        published=published,
        is_admin=auth.is_admin(request),
        # Staff chase captains by name, so they see who has voted (never how) while the vote is open.
        voted=sorted(all_ballots) if auth.is_admin(request) else [],
        seeds_locked=seeds_locked if auth.is_admin(request) else False,
        locked=locked,
        # Strength-of-schedule fairness audit — revealed on the same gate as the
        # seeds themselves (it names who each team draws). None until seeds lock.
        sos=sched.strength_of_schedule() if show_results else None,
        # Saturday draw options — a staff-only decision panel (never public),
        # comparing the locked draw against the two search alternatives.
        sched_options=sched.schedule_options() if auth.is_admin(request) else None,
        # Whether Saturday matches are already materialized — drives the
        # "re-generate to apply" note when staff change the active draw.
        matches_generated=sched.matches_exist() if auth.is_admin(request) else False,
        seed_error="",
        seed_typed={},
    )
    ctx.update(extra)
    return templates.TemplateResponse(request, "seeds.html", ctx, status_code=code)


# ── admin controls (staff only) ──────────────────────────────────────────
SEEDS_FIXED = "The group matches are already built from these seeds. Seeds can no longer change."


def hand_seed_problem(typed: dict[int, int | None], team_ids: list[int]) -> str:
    """Why a hand-typed seed list cannot be saved, or "" when it is a clean 1..N."""
    n = len(team_ids)
    if set(typed) != set(team_ids) or any(v is None for v in typed.values()):
        return f"Give every team a seed from 1 to {n}."
    if sorted(typed.values()) != list(range(1, n + 1)):
        return f"Use each seed 1-{n} exactly once."
    return ""


@router.post("/admin/seeds/set", name="seeds_set")
async def seeds_set(request: Request):
    auth.require_admin(request)
    form = await request.form()
    teams = _teams_by_id()
    typed = {tid: parse.as_int(form.get(f"seed_{tid}")) for tid in teams}
    if seeding.poll_is_open():
        problem = "Close the vote before setting seeds by hand."
    elif sched.matches_exist():
        # The Saturday matches were drawn from the current seeds; renumbering under
        # them would leave the schedule naming a draw that no longer exists.
        problem = SEEDS_FIXED
    else:
        problem = hand_seed_problem(typed, list(teams))
    if problem:
        return _seeds_view(request, code=400, seed_error=problem, seed_typed=typed)
    seeding.set_by_hand(sorted(teams, key=lambda t: typed[t]), request)
    return RedirectResponse(url=request.url_for("seeds"), status_code=303)


@router.post("/admin/poll/open")
async def poll_open(request: Request):
    auth.require_admin(request)
    was_open = seeding.poll_is_open()
    if not was_open and sched.seeds_locked() and not (await request.form()).get("confirmed"):
        return _seeds_view(request, code=409, ask=common.ask(
            "Seeds are already locked. Opening the vote hides the published seeds until you close it "
            "again. The locked seeds themselves do not change. Open the vote anyway?",
            "Open the vote anyway", request.url_for("poll_open"), request.url_for("seeds"), {}))
    admin_audit.setting_change(request, "poll_open", "poll_open", "1")
    if not was_open and config.settings.discord_bot_token:
        await run_in_threadpool(
            notify.notify_captains, list(_teams_by_id()),
            f"The seeding vote for {config.edition_name()} is open. Rank the other teams at "
            f"{common.discord_url(request, 'poll')}")
    return RedirectResponse(url=request.url_for("seeds"), status_code=303)


@router.post("/admin/poll/close")
def poll_close(request: Request):
    auth.require_admin(request)
    admin_audit.setting_change(request, "poll_close", "poll_open", "0")
    return RedirectResponse(url=request.url_for("seeds"), status_code=303)


@router.post("/admin/poll/compute")
def poll_compute(request: Request):
    auth.require_admin(request)
    if seeding.poll_is_open():
        return _seeds_view(request, code=400, seed_error=(
            "Close the vote first. Locking now would leave out every ballot still to come."))
    if sched.matches_exist():
        # A drawn team that is no longer seedable would lose its seed and the rest would
        # renumber under a schedule drawn from the old numbers.
        return _seeds_view(request, code=400, seed_error=SEEDS_FIXED)
    seeding.compute_and_store(request)
    return RedirectResponse(url=request.url_for("seeds"), status_code=303)
