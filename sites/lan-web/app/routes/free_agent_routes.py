"""Free agents: the public list, the player's own listing, and the staff view
that places a free agent on a team.

Placement seats the player directly rather than sending an invite: the invite
exists so a player agrees to join and gives their own alias and SteamID, and a
free agent did both when they listed. The new roster row is confirmed at once
and the listing goes."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse

from .. import admin_audit, auth, common, db, notify, parse, roster_history, steam_openid
from .. import free_agents as fa
from .. import registration as reg
from .. import config
from ..config import settings
from ..templating import templates

router = APIRouter()


STEAM_PROOF_REQUIRED = ("Sign in through Steam first, so we know the SteamID is yours. "
                        "A Steam sign-in lasts half an hour here; if yours ran out, do it again.")

_me = common.signed_in_id
_need_me = common.need_signed_in_id
_clean = common.clean_text


def _ctx(request: Request, **extra) -> dict:
    return common.registration_ctx(request, roles=fa.ROLES, **extra)


def _sees_contact(request: Request, on_team: dict | None) -> bool:
    """Staff, and captains of an approved team in this edition. my_player is
    edition-scoped, so last year's captain reads as no team at all."""
    if on_team and on_team["is_captain"] and auth.team_is_approved(on_team):
        return True
    return auth.is_admin(request)


# ── public ───────────────────────────────────────────────────────────────
@router.get("/free-agents", name="free_agents")
def free_agents_page(request: Request):
    me = _me(request)
    on_team = reg.my_player(me) if me is not None else None
    contact = me is not None and _sees_contact(request, on_team)
    invite_seat, invited = False, set()
    roster_open = bool(on_team and on_team["is_captain"]) and reg.roster_open()
    if roster_open:
        invite_seat = reg.roster_used(on_team["team_id"]) < reg.terms().roster_max
        invited = {i["label"] for i in reg.pending_invites(on_team["team_id"])}
    return templates.TemplateResponse(request, "free_agents.html", _ctx(
        request, agents=fa.public_list(with_contact=contact), show_contact=contact,
        listing=fa.mine(me) if me is not None else None, on_team=on_team,
        roster_open=roster_open, invite_seat=invite_seat, invited=invited))


# ── the player's own listing ─────────────────────────────────────────────
def _form_page(request: Request, me: int, error: str = "", form: dict | None = None,
               code: int = 200):
    listing = fa.mine(me)
    history = (roster_history.for_roster([listing["steam_id"]], settings.edition)
               if listing else None)
    return templates.TemplateResponse(request, "free_agent_form.html", _ctx(
        request, listing=listing, on_team=reg.my_player(me), error=error,
        form=form if form is not None else (listing or {}),
        history=history, id64_of=roster_history.id64_of), status_code=code)


@router.get("/free-agents/me", name="free_agent_me")
def free_agent_me(request: Request):
    me = _me(request)
    if me is None:
        return RedirectResponse(str(request.url_for("login")) + "?next=/free-agents/me",
                                status_code=303)
    return _form_page(request, me)


@router.post("/free-agents/me", name="free_agent_save")
async def free_agent_save(request: Request):
    me = _need_me(request)
    f = await request.form()
    form = {
        "display_name": _clean(f.get("display_name"), fa.ALIAS_MAX),
        "show_steam": 1 if f.get("show_steam") else 0,
        "role": _clean(f.get("role"), 64),
        "experience": _clean(f.get("experience"), fa.SHORT_MAX),
        "availability": _clean(f.get("availability"), fa.SHORT_MAX),
        "notes": fa.clean_notes(f.get("notes")),
    }

    async def fail(msg):
        # The page reads league history over HTTP; keep that off the event loop.
        return await run_in_threadpool(_form_page, request, me, msg, form, 400)

    if not reg.is_open():
        return await fail(reg.status()["reason"])
    if reg.my_player(me):
        return await fail(f"You are already on a {config.edition_name(settings)} roster.")
    if not form["display_name"]:
        return await fail("Your player alias is required.")
    if form["role"] not in fa.ROLES:
        return await fail("Pick a preferred class or role.")
    # The SteamID is the one Steam vouched for; anything typed into the form is ignored.
    # An edit with no fresh sign-in keeps an id Steam already proved, and nothing else.
    listing = fa.mine(me)
    proven = steam_openid.proven(request, me)
    if proven is None and not (listing and listing["steam_verified_at"]):
        return await fail(STEAM_PROOF_REQUIRED)
    if proven is not None and reg.steam_taken(proven.legacy):
        return await fail("That SteamID is already on a roster for this event.")
    rest = (form["show_steam"], form["role"], form["experience"] or None,
            form["availability"] or None, form["notes"] or None)
    if listing and proven is None:
        db.execute(
            "UPDATE lan_free_agents SET display_name=%s, show_steam=%s, role=%s, "
            "experience=%s, availability=%s, notes=%s, updated_at=NOW() "
            "WHERE discord_id=%s AND edition=%s", (form["display_name"], *rest, me, settings.edition))
    elif listing:
        db.execute(
            "UPDATE lan_free_agents SET display_name=%s, steam_id=%s, steam_verified_at=NOW(), "
            "show_steam=%s, role=%s, experience=%s, availability=%s, notes=%s, updated_at=NOW() "
            "WHERE discord_id=%s AND edition=%s",
            (form["display_name"], proven.legacy, *rest, me, settings.edition))
    else:
        u = auth.session_user(request)
        try:
            db.execute(
                "INSERT INTO lan_free_agents (edition, discord_id, discord_name, display_name, "
                "steam_id, steam_verified_at, show_steam, role, experience, availability, notes) "
                "VALUES (%s, %s, %s, %s, %s, NOW(), %s, %s, %s, %s, %s)",
                (settings.edition, me, _clean(u.get("discord_name"), 64) or None,
                 form["display_name"], proven.legacy, *rest))
        except db.IntegrityError as e:
            if db.integrity_cause(e) != "discord":
                raise
            return await fail("You are already listed.")
        await run_in_threadpool(
            notify.staff_alert,
            f"New free agent for {config.edition_name(settings)}: "
            f"**{notify.md(form['display_name'])}** ({notify.md(form['role'])}). "
            f"{common.outbound_url(request, 'admin_free_agents')}")
    steam_openid.forget(request)
    return RedirectResponse(request.url_for("free_agent_me"), status_code=303)


@router.post("/free-agents/me/withdraw", name="free_agent_withdraw")
async def free_agent_withdraw(request: Request):
    # Not gated on registration being open: taking your details off a public
    # page should never depend on a switch.
    me = _need_me(request)
    db.execute("DELETE FROM lan_free_agents WHERE discord_id=%s AND edition=%s",
               (me, settings.edition))
    return RedirectResponse(request.url_for("free_agents"), status_code=303)


# ── staff ────────────────────────────────────────────────────────────────
@router.get("/admin/free-agents", name="admin_free_agents")
def admin_free_agents(request: Request):
    auth.require_admin(request)
    teams = reg.admin_teams()
    for t in teams:
        t["used"] = reg.roster_used(t["id"])
    agents = fa.admin_list()
    ctx = common.base_ctx(request, "admin")
    ctx.update(reg=reg.status(), agents=agents, teams=teams,
               history=roster_history.for_roster([a["steam_id"] for a in agents],
                                                 settings.edition),
               id64_of=roster_history.id64_of,
               error=request.session.pop("fa_error", None),
               done=request.session.pop("fa_done", None))
    return templates.TemplateResponse(request, "admin_free_agents.html", ctx)


def _back(request: Request, error: str | None = None, done: str | None = None) -> RedirectResponse:
    if error:
        request.session["fa_error"] = error
    elif done:
        request.session["fa_done"] = done
    return RedirectResponse(request.url_for("admin_free_agents"), status_code=303)


@router.post("/admin/free-agents/place", name="admin_free_agent_place")
async def admin_free_agent_place(request: Request):
    auth.require_admin(request)
    f = await request.form()
    aid, tid = parse.as_int(f.get("agent_id")), parse.as_int(f.get("team_id"))
    agent = fa.by_id(aid) if aid is not None else None
    team = reg.team(tid) if tid is not None else None
    if agent is None:
        return _back(request, "That free agent is no longer listed.")
    if team is None:
        return _back(request, "Pick a team in this edition.")
    if db.query_one("SELECT id FROM lan_players WHERE discord_id=%s AND edition=%s",
                    (agent["discord_id"], settings.edition)):
        return _back(request, f"{agent['display_name']} is already on a roster.")
    if reg.steam_taken(agent["steam_id"]):
        return _back(request, f"{agent['display_name']}'s SteamID is already on a roster.")
    roster_max = reg.terms().roster_max
    if reg.roster_used(tid) >= roster_max:
        return _back(request, f"{team['name']} has no free seat ({roster_max} max, "
                              "pending invites included).")
    is_sub = 1 if f.get("is_sub") else 0
    seated = ("lan_players", "edition=%s AND team_id=%s AND discord_id=%s",
              (settings.edition, tid, agent["discord_id"]))
    try:
        db.execute_all([
            reg.team_row_lock(tid),
            # The listing's proof travels with its SteamID; a typed listing seats a typed id.
            ("INSERT INTO lan_players (edition, team_id, discord_id, discord_name, steam_id, "
             "steam_verified_at, display_name, is_captain, is_sub) "
             "SELECT edition, %s, discord_id, discord_name, steam_id, steam_verified_at, "
             "display_name, 0, %s "
             f"FROM lan_free_agents WHERE id=%s AND edition=%s AND {reg.ROSTER_HAS_ROOM}",
             (tid, is_sub, aid, settings.edition, *reg.roster_room_params(tid))),
            # Only if the seat was taken: a full roster must not cost the listing.
            ("DELETE FROM lan_free_agents WHERE id=%s AND edition=%s AND EXISTS "
             f"(SELECT 1 FROM {seated[0]} WHERE {seated[1]})",
             (aid, settings.edition, *seated[2])),
            admin_audit.guarded_stmt_request(
                request, "free_agent_place", f"team:{tid}", None,
                f"{agent['display_name']}{' (sub)' if is_sub else ''}",
                table=seated[0], where=seated[1], where_params=seated[2]),
        ])
    except db.IntegrityError:
        return _back(request, f"{agent['display_name']} could not be placed. "
                              "They may have just joined a roster.")
    if not db.query_one(f"SELECT id FROM {seated[0]} WHERE {seated[1]}", seated[2]):
        return _back(request, f"{team['name']} has no free seat ({roster_max} max, "
                              "pending invites included).")
    role = " as a substitute" if is_sub else ""
    told = await run_in_threadpool(
        notify.notify_user, agent["discord_id"],
        f"Staff placed you on **{notify.md(team['name'])}**{role} for "
        f"{config.edition_name(settings)}. "
        f"Your team page: {common.outbound_url(request, 'register_team')}")
    told_captain = await run_in_threadpool(
        notify.notify_captains, [tid],
        f"Staff placed free agent **{agent['display_name']}** on your roster{role}.")
    said = ("The player and the captain were told on Discord." if told and told_captain else
            "Not everyone could be told on Discord; see Captain DMs.")
    return _back(request, done=f"Placed {agent['display_name']} on {team['name']}{role}. {said}")


@router.post("/admin/free-agents/remove", name="admin_free_agent_remove")
async def admin_free_agent_remove(request: Request):
    auth.require_admin(request)
    f = await request.form()
    aid = parse.as_int(f.get("agent_id"))
    agent = fa.by_id(aid) if aid is not None else None
    if agent is None:
        return _back(request, "That listing is already gone.")
    db.execute_all([
        ("DELETE FROM lan_free_agents WHERE id=%s AND edition=%s", (aid, settings.edition)),
        admin_audit.stmt_request(request, "free_agent_remove", f"free_agent:{aid}",
                                 agent["display_name"], None),
    ])
    return _back(request, done=f"Removed {agent['display_name']}'s listing.")
