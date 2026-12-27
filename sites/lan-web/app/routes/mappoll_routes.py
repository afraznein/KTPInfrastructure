"""Captain map-skip poll + public results + admin controls.

Each captain casts one ballot naming the map to skip on Saturday; the most-voted
map is dropped from the Saturday rotation. It is not the play-in map — Sunday's
play-in vetoes BO1 from the full pool."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import admin_audit, auth, common, config, db, event_field, mapskip, notify, seeding
from .. import schedule as sched
from ..templating import templates

router = APIRouter()


def _teams_by_id() -> dict[int, dict]:
    cond, params = event_field.where()
    return {t["id"]: t for t in db.query_all(
        f"SELECT id, name, tag FROM lan_teams WHERE {cond} ORDER BY name", params)}


def _require_field_team(ident: dict):
    if ident["team_id"] not in _teams_by_id():
        raise HTTPException(403, "Your team is awaiting staff approval, so it cannot vote yet.")


def _group_rounds() -> int:
    """Rounds the group stage plays for this field (each one map), for the vote's wording."""
    n = sched.team_count()
    return sched.group_rounds(n if sched.field_ok(n) else 10)


def every_map_played() -> bool:
    """The group stage plays the whole pool, so there is no map to skip."""
    pool = mapskip.pool_maps()
    return bool(pool) and _group_rounds() >= len(pool)


def _ballot_page(request: Request, ident: dict, current, error: str = "", code: int = 200):
    ctx = common.base_ctx(request, "mapskip")
    ctx.update(
        my_team=_teams_by_id().get(ident["team_id"]),
        pool=mapskip.pool_maps(),
        current=current,
        poll_open=mapskip.poll_is_open(),
        group_rounds=_group_rounds(),
        echo={"error": error} if error else None,
    )
    return templates.TemplateResponse(request, "mappoll.html", ctx, status_code=code)


@router.get("/mappoll", name="mappoll")
def mappoll_form(request: Request):
    ident = auth.require_captain(request)
    _require_field_team(ident)
    return _ballot_page(request, ident, mapskip.get_team_ballot(ident["team_id"]))


@router.post("/mappoll")
async def mappoll_submit(request: Request):
    ident = auth.require_captain(request)
    if not mapskip.poll_is_open():
        raise HTTPException(403, "The map-skip poll is closed.")
    _require_field_team(ident)
    form = await request.form()
    skip_map = (form.get("skip_map") or "").strip()
    if every_map_played():
        return _ballot_page(request, ident, None, "Every map in the pool is played, so there is "
                            "no map to skip.", 400)
    if skip_map not in mapskip.pool_maps():
        return _ballot_page(request, ident, mapskip.get_team_ballot(ident["team_id"]),
                            "Pick one map from the pool.", 400)
    mapskip.save_ballot(ident["team_id"], skip_map, submitted_by=ident["discord_id"])
    return RedirectResponse(url=request.url_for("mapskip"), status_code=303)


@router.get("/mapskip", name="mapskip")
def mapskip_page(request: Request):
    teams = _teams_by_id()
    all_ballots = mapskip.get_all_ballots()
    poll_open = mapskip.poll_is_open()
    published = seeding.is_published("map_skip_results_published")
    ident = auth.current_identity(request)
    # Blind poll: the tally and ballots stay hidden while voting is open from
    # anyone on a competing team — staff-captains included — so no one peeks
    # before their team votes. After it closes they stay staff-only until an
    # admin publishes the result.
    show_results = seeding.reveal_poll_results(
        auth.is_admin(request), poll_open, published, viewer_on_team=bool(ident and ident["team_id"]))
    ordered, counts = mapskip.tally(all_ballots, mapskip.pool_maps())
    ctx = common.base_ctx(request, "mapskip")
    # The vote comes before the draw, so the page opens with the poll, not with the schedule.
    if not (poll_open or all_ballots or published):
        held = common.held_page(request, ctx, "Map-skip vote", "The map-skip vote",
                                note=common.VOTE_NOT_OPEN)
        if held:
            return held
    ctx.update(
        teams=teams,
        ballots=all_ballots if show_results else {},
        submitted=sorted(all_ballots.keys()) if show_results else [],
        submitted_count=len(all_ballots),
        # When blind, fall back to pool order (not vote-count order) so the
        # leading map isn't even implied by ordering; tally/counts are withheld.
        ordered=ordered if show_results else mapskip.pool_maps(),
        counts=counts if show_results else {},
        total=sum(counts.values()) if show_results else 0,
        poll_open=poll_open,
        locked=mapskip.locked_skip_map(),
        every_map_played=every_map_played(),
        show_results=show_results,
        published=published,
        is_admin=auth.is_admin(request),
        group_rounds=_group_rounds(),
    )
    return templates.TemplateResponse(request, "mapskip.html", ctx)


# ── admin controls (staff only) ──────────────────────────────────────────
@router.post("/admin/mappoll/open")
def mappoll_open(request: Request):
    auth.require_admin(request)
    was_open = mapskip.poll_is_open()
    admin_audit.setting_change(request, "mappoll_open", "map_skip_poll_open", "1")
    if not was_open and config.settings.discord_bot_token:
        notify.notify_captains(
            list(_teams_by_id()),
            f"The map-skip vote for {config.edition_name()} is open. Pick the map to drop at "
            f"{common.discord_url(request, 'mappoll')}")
    return RedirectResponse(url=request.url_for("mapskip"), status_code=303)


@router.post("/admin/mappoll/close")
def mappoll_close(request: Request):
    auth.require_admin(request)
    admin_audit.setting_change(request, "mappoll_close", "map_skip_poll_open", "0")
    return RedirectResponse(url=request.url_for("mapskip"), status_code=303)


@router.post("/admin/mappoll/compute")
def mappoll_compute(request: Request):
    auth.require_admin(request)
    mapskip.compute_and_store(request)
    return RedirectResponse(url=request.url_for("mapskip"), status_code=303)
