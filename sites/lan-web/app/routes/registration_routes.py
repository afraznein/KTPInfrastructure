"""Team registration: the public list, the captain's form, invite links, and
the staff view that approves and exports.

A captain registers a team and is its first player; every other seat is an
invite link that a player opens, signs in to and accepts. A link is single-use,
bound to one team in this edition, and stops working when registration closes."""
from __future__ import annotations

import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, Response

from .. import admin_audit, admin_registration_view, auth, common, db, notify, paid, parse, steam_openid
from .. import free_agents as fa
from .. import registration as reg
from .. import roster_history
from .. import config
from ..config import settings
from ..templating import templates
from .. import team_exit

router = APIRouter()

FLASH = "reg_links"
RULES_REQUIRED = "Tick the box to accept the event rules, code of conduct and venue policy."
STEAM_TAKEN = "That SteamID is already on a roster for this event."
STEAM_PROOF_REQUIRED = ("Sign in through Steam first, so we know the SteamID is yours. "
                        "A Steam sign-in lasts half an hour here; if yours ran out, do it again.")
ALREADY_ROSTERED = "You are already on a {} roster."
ALREADY_ON_TEAM = "You are already on this team, so this invite is not needed. We withdrew it."


_me = common.signed_in_id
_need_me = common.need_signed_in_id
_clean = common.clean_text


def _flash(request: Request, label: str, url: str) -> None:
    links = list(request.session.get(FLASH) or [])
    links.append({"label": label, "url": url})
    request.session[FLASH] = links[-12:]


def _invite_url(request: Request, raw: str) -> str:
    return str(request.url_for("invite_page", token=raw))


_ctx = common.registration_ctx


def _age(then, now) -> str:
    """How long ago a link was made, both times read off the database's own clock."""
    try:
        if isinstance(then, str):
            then = datetime.datetime.fromisoformat(then)
        if isinstance(now, str):
            now = datetime.datetime.fromisoformat(now)
        mins = max(0, int((now - then).total_seconds() // 60))
    except (TypeError, ValueError):
        return ""
    if mins < 2:
        return "link made just now"
    if mins < 120:
        return f"link made {mins} min ago"
    if mins < 48 * 60:
        return f"link made {mins // 60} h ago"
    return f"link made {mins // (24 * 60)} days ago"


def _date_invites(invites: list[dict]) -> None:
    if not invites:
        return
    now = (db.query_one("SELECT NOW() AS now") or {}).get("now")
    for i in invites:
        i["made"] = _age(i.get("sent_at") or i.get("created_at"), now)


# ── public ───────────────────────────────────────────────────────────────
@router.get("/registration", name="registration")
def registration_page(request: Request):
    # Signing up only: the public list of teams is /teams, and says the same place count.
    me = _me(request)
    return templates.TemplateResponse(request, "registration.html", _ctx(
        request, taken=reg.team_count(), pending=reg.pending_count(),
        seats=reg.seats(), mine=reg.my_player(me) if me is not None else None))


# ── captain ──────────────────────────────────────────────────────────────
def _captain_page(request: Request, me: int, error: str = "", form: dict | None = None,
                  code: int = 200):
    mine = reg.my_player(me)
    ctx = _ctx(request, mine=mine, error=error, form=form or {},
               links=request.session.pop(FLASH, None) or [])
    if mine:
        # A rostered player's page edits the roster, so "open" means the roster window.
        ctx["reg"] = {**ctx["reg"], **reg.roster_status()}
        ctx["team"] = reg.team(mine["team_id"])
        if ctx["team"]:
            reg.mark_refused([ctx["team"]])
        ctx["players"] = reg.players(mine["team_id"])
        ctx["short"] = reg.short_of(len(ctx["players"]))
        waiting = reg.pending_invites(mine["team_id"])
        ctx["invited"] = len(waiting)
        ctx["invites"] = waiting if mine["is_captain"] else []
        # Staff see refused DMs on their page; the captain is the one who can fix it.
        failed = notify.last_failure(me) if mine["is_captain"] else None
        ctx["dm_failed"] = admin_registration_view.when(failed["failed_at"]) if failed else ""
        _date_invites(ctx["invites"])
        ctx["used"] = reg.roster_used(mine["team_id"])
        ctx["history"] = roster_history.for_roster(
            [p["steam_id"] for p in ctx["players"]] + [i["steam_hint"] for i in ctx["invites"]],
            settings.edition)
        ctx["id64_of"] = roster_history.id64_of
        ctx["rules_owed"] = not mine["accepted_rules_at"]
        # Paid marks: the captain sees the whole roster's, a player only their own.
        paid.annotate([{"players": ctx["players"]}])
        ctx["payment_info"] = settings.payment_info
    else:
        ctx["cap_reached"] = reg.team_cap_reached()
    return templates.TemplateResponse(request, "register_team.html", ctx, status_code=code)


async def _captain_page_off_loop(*args, **kw):
    """The page reads league history over HTTP; that call must not hold the event loop."""
    return await run_in_threadpool(_captain_page, *args, **kw)


@router.get("/register", name="register_team")
def register_page(request: Request):
    me = _me(request)
    if me is None:
        return RedirectResponse(str(request.url_for("login")) + "?next=/register", status_code=303)
    return _captain_page(request, me)


@router.post("/register", name="register_create")
async def register_create(request: Request):
    me = _need_me(request)
    f = await request.form()
    form = {k: f.get(k) or "" for k in ("name", "tag", "display_name")}
    name, tag = _clean(form["name"], 64), _clean(form["tag"], 16) or None
    alias = _clean(form["display_name"], 64)

    async def fail(msg):
        return await _captain_page_off_loop(request, me, msg, form, 400)

    if not reg.is_open():
        return await fail(reg.status()["reason"])
    if reg.my_player(me):
        return await fail(f"You are already on a {config.edition_name(settings)} roster.")
    if reg.team_cap_reached():
        return await fail("Registration is full.")
    if not name:
        return await fail("A team name is required.")
    if not alias:
        return await fail("Your player alias is required.")
    # The SteamID is the one Steam vouched for; anything typed into the form is ignored.
    proven = steam_openid.proven(request, me)
    if proven is None:
        return await fail(STEAM_PROOF_REQUIRED)
    steam = proven.legacy
    if reg.steam_taken(steam):
        return await fail(STEAM_TAKEN)
    if not f.get("accept_rules"):
        return await fail(RULES_REQUIRED)
    u = auth.session_user(request)
    try:
        # The captain row finds its team by the (edition, name) key, so both land
        # in one transaction without needing the new team's id back first.
        db.execute_all([
            *reg.team_cap_lock(),
            reg.team_insert_within_cap(name, tag, me),
            ("INSERT INTO lan_players (edition, team_id, discord_id, discord_name, steam_id, "
             "steam_verified_at, display_name, is_captain, is_sub, accepted_rules_at) "
             "SELECT edition, id, %s, %s, %s, NOW(), %s, 1, 0, NOW() FROM lan_teams "
             "WHERE edition=%s AND name=%s AND registered_by=%s",
             (me, _clean(u.get("discord_name"), 64) or None, steam, alias, settings.edition,
              name, me)),
        ])
    except db.IntegrityError as e:
        cause = db.integrity_cause(e)
        if cause == "name":
            return await fail(f"A team called {name!r} is already registered.")
        if cause == "discord":
            return await fail(ALREADY_ROSTERED.format(config.edition_name(settings)))
        if cause == "steam":
            return await fail(STEAM_TAKEN)
        raise
    if not reg.my_player(me):
        return await fail("Registration is full.")
    steam_openid.forget(request)
    shown = f"{name} [{tag}]" if tag else name
    await run_in_threadpool(
        notify.staff_alert,
        f"New team registered for {config.edition_name(settings)}: **{notify.md(shown)}**, "
        f"captain {notify.md(alias)}. Awaiting approval: "
        f"{common.outbound_url(request, 'admin_registration')}")
    return RedirectResponse(request.url_for("register_team"), status_code=303)


@router.post("/register/rules", name="register_rules")
async def register_rules(request: Request):
    # Not gated on registration being open: a player registered before the box
    # existed can still acknowledge after the close.
    me = _need_me(request)
    f = await request.form()
    mine = reg.my_player(me)
    if not mine:
        raise HTTPException(403, "You are not on a roster for this event.")
    if not f.get("accept_rules"):
        return await _captain_page_off_loop(request, me, RULES_REQUIRED, code=400)
    reg.accept_rules(mine["id"])
    return RedirectResponse(request.url_for("register_team"), status_code=303)


def _need_captain(request: Request) -> tuple[int, dict]:
    me = _need_me(request)
    mine = reg.my_player(me)
    if not mine or not mine["is_captain"]:
        raise HTTPException(403, "Only the team's captain can change its registration.")
    return me, mine


@router.post("/register/team", name="register_edit")
async def register_edit(request: Request):
    me, mine = _need_captain(request)
    f = await request.form()
    name, tag = _clean(f.get("name"), 64), _clean(f.get("tag"), 16) or None
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    if not name:
        return await _captain_page_off_loop(request, me, "A team name is required.", code=400)
    tid = mine["team_id"]
    t = reg.team(tid)
    done = RedirectResponse(request.url_for("register_team"), status_code=303)
    if (t["name"], t["tag"]) == (name, tag):
        # Asking for the current name withdraws a waiting rename.
        if t["pending_name"] is not None:
            db.execute("UPDATE lan_teams SET pending_name=NULL, pending_tag=NULL, "
                       "pending_name_at=NULL WHERE id=%s AND edition=%s", (tid, settings.edition))
        return done
    if t["pending_name"] is not None and (t["pending_name"], t["pending_tag"]) == (name, tag):
        return done
    if reg.rename_taken(tid, name):
        return await _captain_page_off_loop(request, me, f"A team called {name!r} is already registered.",
                                            code=400)
    # Held for staff on every team: the public pages keep the old name until confirmed.
    db.execute("UPDATE lan_teams SET pending_name=%s, pending_tag=%s, pending_name_at=NOW() "
               "WHERE id=%s AND edition=%s", (name, tag, tid, settings.edition))
    await run_in_threadpool(
        notify.staff_alert,
        f"**{notify.md(reg.shown_name(t['name'], t['tag']))}** asks to be renamed "
        f"**{notify.md(reg.shown_name(name, tag))}** for {config.edition_name(settings)}. "
        f"Confirm or reject: {common.outbound_url(request, 'admin_registration')}")
    return done


@router.post("/register/invite", name="register_invite_add")
async def register_invite_add(request: Request):
    me, mine = _need_captain(request)
    f = await request.form()
    label = _clean(f.get("label"), 64)
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    if not label:
        return await _captain_page_off_loop(request, me, "Give the player a name so you can tell the links apart.",
                             code=400)
    hint = None
    if (f.get("steam_hint") or "").strip():
        hint, err = reg.steam_or_error(f.get("steam_hint"))
        if err:
            return await _captain_page_off_loop(request, me, err, code=400)
    roster_max = reg.terms().roster_max
    full = (f"Your roster is full ({roster_max} players, substitutes "
            "included). Cancel an invite or remove a player first.")
    if reg.roster_used(mine["team_id"]) >= roster_max:
        return await _captain_page_off_loop(request, me, full, code=400)
    raw, digest = reg.new_token()
    db.execute_all([
        reg.team_row_lock(mine["team_id"]),
        ("INSERT INTO lan_invites (edition, team_id, token_hash, label, steam_hint, is_sub, "
         "created_by, sent_at) "
         f"SELECT edition, id, %s, %s, %s, %s, %s, NOW() FROM lan_teams "
         f"WHERE id=%s AND edition=%s AND {reg.ROSTER_HAS_ROOM}",
         (digest, label, hint, 1 if f.get("is_sub") else 0, me, mine["team_id"], settings.edition,
          *reg.roster_room_params(mine["team_id"]))),
    ])
    if not db.query_one("SELECT id FROM lan_invites WHERE token_hash=%s", (digest,)):
        return await _captain_page_off_loop(request, me, full, code=400)
    _flash(request, label, _invite_url(request, raw))
    return RedirectResponse(request.url_for("register_team"), status_code=303)


@router.post("/register/invite/free-agent", name="register_invite_free_agent")
async def register_invite_free_agent(request: Request):
    """One step from a free-agent card to a link for that player. The link is shown
    to the captain to send; nothing is sent to the player from here."""
    me, mine = _need_captain(request)
    f = await request.form()
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    aid = parse.as_int(f.get("agent_id"))
    agent = fa.listed(aid) if aid is not None else None
    if agent is None:
        return await _captain_page_off_loop(request, me, "That free agent is no longer listed.",
                                            code=400)
    label = _clean(agent["display_name"], 64)
    if any(i["label"] == label for i in reg.pending_invites(mine["team_id"])):
        return await _captain_page_off_loop(
            request, me, f"You already have an invite waiting for {label}. Use New link on it "
            "if they need the link again.", code=400)
    roster_max = reg.terms().roster_max
    full = (f"Your roster is full ({roster_max} players, substitutes "
            "included). Cancel an invite or remove a player first.")
    if reg.roster_used(mine["team_id"]) >= roster_max:
        return await _captain_page_off_loop(request, me, full, code=400)
    # The SteamID rides along only if the player chose to show it publicly.
    hint = agent["steam_id"] if agent["show_steam"] else None
    raw, digest = reg.new_token()
    db.execute_all([
        reg.team_row_lock(mine["team_id"]),
        ("INSERT INTO lan_invites (edition, team_id, token_hash, label, steam_hint, is_sub, "
         "created_by, sent_at) "
         f"SELECT edition, id, %s, %s, %s, 0, %s, NOW() FROM lan_teams "
         f"WHERE id=%s AND edition=%s AND {reg.ROSTER_HAS_ROOM}",
         (digest, label, hint, me, mine["team_id"], settings.edition,
          *reg.roster_room_params(mine["team_id"]))),
    ])
    if not db.query_one("SELECT id FROM lan_invites WHERE token_hash=%s", (digest,)):
        return await _captain_page_off_loop(request, me, full, code=400)
    _flash(request, label, _invite_url(request, raw))
    return RedirectResponse(request.url_for("register_team"), status_code=303)


def _rotate(invite_id, team_id: int | None) -> tuple[str, dict, tuple] | None:
    """A new link for a waiting invite, as (raw token, invite row, the UPDATE to run).
    Running it kills the old link. None if no such invite is waiting (on this
    team, when one is given)."""
    if invite_id is None:
        return None
    sql = ("SELECT id, label, team_id FROM lan_invites WHERE id=%s AND edition=%s "
           "AND accepted_at IS NULL AND revoked_at IS NULL")
    params = [invite_id, settings.edition]
    if team_id is not None:
        sql += " AND team_id=%s"
        params.append(team_id)
    row = db.query_one(sql, tuple(params))
    if not row:
        return None
    raw, digest = reg.new_token()
    return raw, row, ("UPDATE lan_invites SET token_hash=%s, sent_at=NOW(), "
                      "send_count=send_count+1 WHERE id=%s AND accepted_at IS NULL "
                      "AND revoked_at IS NULL", (digest, invite_id))


@router.post("/register/invite/resend", name="register_invite_resend")
async def register_invite_resend(request: Request):
    me, mine = _need_captain(request)
    f = await request.form()
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    rot = _rotate(parse.as_int(f.get("invite_id")), mine["team_id"])
    if rot is None:
        return await _captain_page_off_loop(request, me, "That invite is no longer waiting.", code=400)
    raw, row, stmt = rot
    db.execute(*stmt)
    _flash(request, row["label"], _invite_url(request, raw))
    return RedirectResponse(request.url_for("register_team"), status_code=303)


@router.post("/register/invite/cancel", name="register_invite_cancel")
async def register_invite_cancel(request: Request):
    me, mine = _need_captain(request)
    f = await request.form()
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    iid = parse.as_int(f.get("invite_id"))
    db.execute("UPDATE lan_invites SET revoked_at=NOW(), revoked_by=%s WHERE id=%s AND team_id=%s "
               "AND edition=%s AND accepted_at IS NULL AND revoked_at IS NULL",
               (me, iid, mine["team_id"], settings.edition))
    return RedirectResponse(request.url_for("register_team"), status_code=303)


@router.post("/register/player/remove", name="register_player_remove")
async def register_player_remove(request: Request):
    me, mine = _need_captain(request)
    f = await request.form()
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    pid = parse.as_int(f.get("player_id"))
    gone = team_exit.remove(request, mine["team_id"], pid) if pid is not None else None
    if gone:
        await run_in_threadpool(
            notify.notify_user, gone["discord_id"],
            f"Your captain took you off **{notify.md(mine['team_name'])}** for "
            f"{config.edition_name(settings)}. You are free to join another team or list "
            "yourself as a free agent.")
    return RedirectResponse(request.url_for("register_team"), status_code=303)


@router.post("/register/withdraw", name="register_withdraw")
async def register_withdraw(request: Request):
    me, mine = _need_captain(request)
    f = await request.form()
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    t = reg.team(mine["team_id"])
    if _clean(f.get("confirm_name"), 64) != t["name"]:
        return await _captain_page_off_loop(request, me, "To withdraw, type the team name exactly as shown.",
                             code=400)
    if team_exit.in_draw(t["id"]):
        return await _captain_page_off_loop(request, me, "Your team is already seeded or in the draw. "
                                          "Ask staff to withdraw it.", code=400)
    players = team_exit.roster(t["id"])
    team_exit.withdraw(request, t)
    if reg.team(t["id"]) is None:
        await run_in_threadpool(
            notify.notify_users, [p["discord_id"] for p in players if not p["is_captain"]],
            f"Your captain withdrew **{notify.md(t['name'])}** from {config.edition_name(settings)}. "
            "You are free to join another team or list yourself as a free agent.")
    return RedirectResponse(request.url_for("register_team"), status_code=303)


@router.post("/register/leave", name="register_leave")
async def register_leave(request: Request):
    me = _need_me(request)
    f = await request.form()
    mine = reg.my_player(me)
    if not mine:
        raise HTTPException(403, "You are not on a roster for this event.")
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    if mine["is_captain"]:
        return await _captain_page_off_loop(request, me, "A captain cannot leave. Hand the captaincy to "
                                          "another player first, or withdraw the team.", code=400)
    if not f.get("confirm"):
        return await _captain_page_off_loop(request, me, "Tick the box to confirm you are leaving.", code=400)
    p = db.query_one("SELECT id, team_id, display_name, steam_id, discord_id, paid_at, paid_by "
                     "FROM lan_players WHERE id=%s AND edition=%s", (mine["id"], settings.edition))
    team_exit.leave(request, p)
    await run_in_threadpool(
        notify.notify_captains, [p["team_id"]],
        f"**{notify.md(p['display_name'])}** left your {config.edition_name(settings)} roster. "
        "Their place is open again.")
    return RedirectResponse(request.url_for("register_team"), status_code=303)


@router.post("/register/captain", name="register_hand_over")
async def register_hand_over(request: Request):
    me, mine = _need_captain(request)
    f = await request.form()
    if not (rs := reg.roster_status())["open"]:
        return await _captain_page_off_loop(request, me, rs["reason"], code=400)
    pid = parse.as_int(f.get("player_id"))
    to = db.query_one(
        "SELECT id, display_name, discord_id FROM lan_players WHERE id=%s AND team_id=%s AND edition=%s "
        "AND is_captain=0 AND discord_id IS NOT NULL",
        (pid, mine["team_id"], settings.edition)) if pid is not None else None
    if to is None:
        return await _captain_page_off_loop(request, me, "Pick a player on your roster who has signed in "
                                          "with Discord.", code=400)
    team_exit.hand_over(request, mine["team_id"], mine, to)
    # The hand-over can lose a race with a leave; only the player who holds it is told.
    now = db.query_one("SELECT is_captain FROM lan_players WHERE id=%s AND edition=%s",
                       (to["id"], settings.edition))
    if now and now["is_captain"]:
        await run_in_threadpool(
            notify.notify_user, to["discord_id"],
            f"**{notify.md(mine['display_name'])}** made you captain of "
            f"**{notify.md(mine['team_name'])}** for {config.edition_name(settings)}. "
            f"Manage the team at {common.discord_url(request, 'register_team')}")
    return RedirectResponse(request.url_for("register_team"), status_code=303)


# ── invite links ─────────────────────────────────────────────────────────
def _invite_view(request: Request, token: str, error: str = "", form: dict | None = None,
                 code: int = 200):
    inv = reg.invite_by_token(token)
    me = _me(request)
    state = "ok"
    if inv is None:
        state, code = "unknown", 404 if code == 200 else code
    elif inv["revoked_at"]:
        state = "revoked"
    elif inv["accepted_at"]:
        state = "used"
    elif not reg.roster_open():
        state = "closed"
    ctx = _ctx(request, invite=inv, token=token, state=state, error=error, form=form or {},
               mine=reg.my_player(me) if me is not None else None)
    ctx["reg"] = {**ctx["reg"], **reg.roster_status()}
    return templates.TemplateResponse(request, "invite.html", ctx, status_code=code)


@router.get("/invite/{token}", name="invite_page")
def invite_page(request: Request, token: str):
    return _invite_view(request, token)


@router.post("/invite/{token}", name="invite_accept")
async def invite_accept(request: Request, token: str):
    me = _need_me(request)
    f = await request.form()
    form = {"display_name": f.get("display_name") or ""}

    def fail(msg, code=400):
        return _invite_view(request, token, msg, form, code)

    if not (rs := reg.roster_status())["open"]:
        return fail(rs["reason"])
    inv = reg.invite_by_token(token)
    if inv is None:
        return fail("This invite link is not valid.", 404)
    if inv["revoked_at"] or inv["accepted_at"]:
        return fail("This invite link has already been used or withdrawn.", 410)
    if mine := reg.my_player(me):
        if mine["team_id"] == inv["team_id"]:
            # The player is already seated, so the link only holds a roster place nobody will use.
            db.execute("UPDATE lan_invites SET revoked_at=NOW(), revoked_by=%s WHERE id=%s "
                       "AND accepted_at IS NULL AND revoked_at IS NULL", (me, inv["id"]))
            return fail(ALREADY_ON_TEAM, 409)
        return fail(f"You are already on a {config.edition_name(settings)} roster.")
    alias = _clean(form["display_name"], 64)
    if not alias:
        return fail("Your player alias is required.")
    proven = steam_openid.proven(request, me)
    if proven is None:
        return fail(STEAM_PROOF_REQUIRED)
    steam = proven.legacy
    claim = reg.staff_row_for(inv["team_id"], steam)
    if reg.steam_owner(reg.steam_key(steam), exclude=claim["id"] if claim else None):
        return fail(STEAM_TAKEN)
    if not f.get("accept_rules"):
        return fail(RULES_REQUIRED)
    u = auth.session_user(request)
    name = _clean(u.get("discord_name"), 64) or None
    if claim:
        # Staff already seated this SteamID on the team; the player takes that row over.
        seat = ("UPDATE lan_players SET discord_id=%s, discord_name=%s, steam_id=%s, "
                "steam_verified_at=NOW(), display_name=%s, invite_id=%s, "
                "accepted_rules_at=COALESCE(accepted_rules_at, NOW()) "
                "WHERE id=%s AND edition=%s AND team_id=%s AND discord_id IS NULL AND invite_id IS NULL "
                "AND EXISTS (SELECT 1 FROM lan_invites WHERE id=%s AND accepted_at IS NULL "
                "AND revoked_at IS NULL)",
                (me, name, steam, alias, inv["id"], claim["id"], settings.edition, inv["team_id"],
                 inv["id"]))
    else:
        # The seat comes from the invite row itself, so a link revoked or used a
        # moment ago seats nobody; the unique invite_id catches a racing accept.
        seat = ("INSERT INTO lan_players (edition, team_id, discord_id, discord_name, steam_id, "
                "steam_verified_at, display_name, is_captain, is_sub, invite_id, accepted_rules_at) "
                "SELECT edition, team_id, %s, %s, %s, NOW(), %s, 0, is_sub, id, NOW() FROM lan_invites "
                "WHERE id=%s AND edition=%s AND accepted_at IS NULL AND revoked_at IS NULL",
                (me, name, steam, alias, inv["id"], settings.edition))
    used = ("UPDATE lan_invites SET accepted_at=NOW(), accepted_by=%s "
            "WHERE id=%s AND accepted_at IS NULL AND revoked_at IS NULL", (me, inv["id"]))
    if claim:
        # A row taken by someone else a moment ago leaves the link unspent.
        used = (used[0] + " AND EXISTS (SELECT 1 FROM lan_players WHERE id=%s AND invite_id=%s)",
                used[1] + (claim["id"], inv["id"]))
    try:
        db.execute_all([seat, used])
    except db.IntegrityError as e:
        cause = db.integrity_cause(e)
        if cause == "steam":
            return fail(STEAM_TAKEN)
        if cause == "discord":
            return fail(ALREADY_ROSTERED.format(config.edition_name(settings)))
        if cause == "invite":
            return fail("This invite link has already been used or withdrawn.", 410)
        raise
    if not db.query_one("SELECT id FROM lan_players WHERE invite_id=%s AND discord_id=%s",
                        (inv["id"], me)):
        return fail("This invite link has already been used or withdrawn.", 410)
    steam_openid.forget(request)
    await run_in_threadpool(
        notify.notify_captains, [inv["team_id"]],
        f"**{notify.md(alias)}** accepted your invite ({notify.md(inv['label'])}) and is on "
        f"your {config.edition_name(settings)} roster. "
        f"Manage the team at {common.discord_url(request, 'register_team')}")
    return RedirectResponse(request.url_for("register_team"), status_code=303)


# ── staff ────────────────────────────────────────────────────────────────
@router.get("/admin/registration", name="admin_registration")
def admin_registration(request: Request):
    auth.require_admin(request)
    teams = reg.admin_teams()
    ctx = common.base_ctx(request, "admin")
    history = roster_history.for_roster(
        [p["steam_id"] for t in teams for p in t["players"] if p["steam_id"]], settings.edition)
    flagged = sum(1 for h in history["players"].values()
                  if roster_history.suspended(h["league"]))
    fee = paid.annotate(teams)
    status = reg.status()
    view = admin_registration_view
    for t in teams:
        t["short"] = reg.short_of(len(t["players"]))
        t["flags"] = view.flags(t, history)
    fee_on = bool(status["entry_fee"])
    show = request.query_params.get("show") or "all"
    show = show if show in view.shows(fee_on) else "all"
    q = (request.query_params.get("q") or "").strip()[:80]
    picked = view.pick(teams, q, show)
    ctx.update(reg=status, teams=picked, groups=view.groups(picked), counts=view.counts(teams),
               all_teams=len(teams), fee=fee, fee_on=fee_on, show_labels=view.SHOW_LABELS,
               seats=reg.seats(), q=q, show=show, shows=view.shows(fee_on), when=view.when,
               known=view.names(teams), reason_max=view.REASON_MAX, db_clock=view.db_clock(),
               history=history, id64_of=roster_history.id64_of, league_flagged=flagged,
               links=request.session.pop(FLASH, None) or [],
               result=request.session.pop(view.RESULT, None),
               opened=parse.as_int(request.query_params.get("open")),
               confirmed=sum(len(t["players"]) for t in teams),
               invited=sum(len(t["invites"]) for t in teams))
    ctx["is_master"] = auth.is_master_admin(request)
    ctx["invite_links_open"] = reg.roster_status()["open"]
    ctx["places"] = sum(1 for t in teams if not t.get("sent_back"))
    ctx["field_full"] = bool(status["team_cap"]) and ctx["places"] >= status["team_cap"]
    return templates.TemplateResponse(request, "admin_registration.html", ctx)


@router.get("/admin/registration.csv", name="admin_registration_csv")
def admin_registration_csv(request: Request):
    auth.require_admin(request)
    teams = reg.admin_teams()
    paid.annotate(teams)
    body = reg.export_csv(teams, reg.export_marks())
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="registration-{settings.edition}.csv"',
        "Cache-Control": "no-store"})


def _back(request: Request, f=None, text: str = "", ok: bool = True,
          anchor: str = "") -> RedirectResponse:
    """Back to the staff page with the search and filter kept, a result line, and
    the row that was acted on."""
    if text:
        team = parse.as_int(anchor[5:]) if anchor.startswith("team-") else None
        admin_registration_view.say(request.session, text, ok, team)
    return RedirectResponse(admin_registration_view.back_url(
        str(request.url_for("admin_registration")), f, anchor), status_code=303)


@router.post("/admin/registration/approve", name="admin_registration_approve")
async def admin_registration_approve(request: Request):
    me = auth.require_admin(request)
    f = await request.form()
    tid = parse.as_int(f.get("team_id"))
    t = reg.team(tid) if tid is not None else None
    if not t or not t["registered_by"]:
        raise HTTPException(400, "No such registered team in this edition.")
    approve = bool(f.get("approve"))
    here = f"team-{tid}"
    if approve == bool(t["approved_at"]):
        return _back(request, f, f"Not done: {t['name']} is already "
                                 f"{'approved' if approve else 'waiting for approval'}.", False, here)
    why = common.clean_text(f.get("reason"), admin_registration_view.REASON_MAX)
    if not approve and not why:
        raise HTTPException(400, "Say why the team goes back to pending; the captain is told.")

    def full():
        return _back(request, f, f"Not done: the field is full ({reg.team_count()} of "
                                 f"{reg.terms().team_cap} places taken), and {t['name']} was sent "
                                 "back or refused, so it holds no place. Approve it once a place frees up, "
                                 "or raise the team cap first.", False, here)

    if approve:
        # A sent-back team holds no place, so approving it again takes one. This early
        # read only words the refusal; the guarded UPDATE decides under the cap lock.
        if reg.is_sent_back(tid) and reg.field_full():
            return full()
        audit = admin_audit.guarded_stmt_request(
            request, "team_approve", f"team:{tid}", "pending", "approved", table="lan_teams",
            where="id=%s AND edition=%s AND approved_by=%s AND approved_at IS NOT NULL",
            where_params=(tid, settings.edition, int(me)))
        db.execute_all([*reg.team_cap_lock(), reg.approve_within_cap(tid, me), audit])
        if not (reg.team(tid) or {}).get("approved_at"):
            return full()
    else:
        db.execute_all([
            ("UPDATE lan_teams SET approved_at=NULL, approved_by=NULL WHERE id=%s AND edition=%s",
             (tid, settings.edition)),
            admin_audit.stmt_request(request, "team_unapprove", f"team:{tid}",
                                     "approved", f"pending: {why}")])
    edition = config.edition_name(settings)
    if approve:
        msg = (f"**{notify.md(t['name'])}** is approved for {edition} and now listed on the public "
               "teams page.")
    else:
        place = (" It gives up its place in the field until staff approve it again, so another "
                 "team can take it." if reg.terms().team_cap else "")
        msg = (f"**{notify.md(t['name'])}** is back to awaiting approval for {edition}.{place} "
               f"Staff gave this reason: {notify.md(why)}")
    told = await run_in_threadpool(notify.notify_captains, [tid], msg)
    if approve:
        said = (f"Approved {t['name']}. The captain was told on Discord." if told else
                f"Approved {t['name']}. The captain could not be told on Discord; see Captain DMs.")
    else:
        said = (f"Sent {t['name']} back to waiting. The captain was told your reason." if told else
                f"Sent {t['name']} back to waiting. The captain could not be told on Discord.")
    return _back(request, f, said, True, here)


@router.post("/admin/registration/refuse", name="admin_registration_refuse")
async def admin_registration_refuse(request: Request):
    """Staff: say no to a waiting team. The team and its roster stay, holding no
    place, and approving it later still works."""
    auth.require_admin(request)
    f = await request.form()
    tid = parse.as_int(f.get("team_id"))
    t = reg.team(tid) if tid is not None else None
    if not t or not t["registered_by"]:
        raise HTTPException(400, "No such registered team in this edition.")
    here = f"team-{tid}"
    if t["approved_at"]:
        return _back(request, f, f"Not done: {t['name']} is already approved. "
                                 "Send it back first if that was a mistake.", False, here)
    if tid in reg.refusals([tid]):
        return _back(request, f, f"Not done: {t['name']} was already refused.", False, here)
    why = common.clean_text(f.get("reason"), admin_registration_view.REASON_MAX)
    if not why:
        return _back(request, f, f"Not done: say why {t['name']} is refused; the captain is told.",
                     False, here)
    # The row is the refusal, so it is written only while the team is still waiting.
    db.execute_all([admin_audit.guarded_stmt_request(
        request, "team_refuse", f"team:{tid}", "pending", f"refused: {why}", table="lan_teams",
        where="id=%s AND edition=%s AND approved_at IS NULL", where_params=(tid, settings.edition))])
    if tid not in reg.refusals([tid]):
        return _back(request, f, f"Not done: {t['name']} was approved a moment ago.", False, here)
    told = await run_in_threadpool(
        notify.notify_captains, [tid],
        f"Staff did not accept **{notify.md(t['name'])}** for {config.edition_name(settings)}. "
        f"They gave this reason: {notify.md(why)}\nThe team holds no place. If this can be put "
        "right, talk to staff: they can still approve it.")
    return _back(request, f, f"Refused {t['name']}. " + (
        "The captain was told your reason." if told else
        "The captain could not be told on Discord."), True, here)


@router.post("/admin/registration/rename", name="admin_registration_rename")
async def admin_registration_rename(request: Request):
    auth.require_admin(request)
    f = await request.form()
    tid = parse.as_int(f.get("team_id"))
    t = reg.team(tid) if tid is not None else None
    if not t:
        raise HTTPException(400, "No such team in this edition.")
    # The name staff saw on the page: a captain who asks again in between is not confirmed blind.
    seen_name, seen_tag = f.get("pending_name") or "", f.get("pending_tag") or ""
    here = f"team-{tid}"
    if t["pending_name"] is None or (t["pending_name"], t["pending_tag"] or "") != (seen_name, seen_tag):
        return _back(request, f, "Not done: that rename request has changed or is gone. Look again.",
                     False, here)
    confirm = bool(f.get("confirm"))
    was, asked = reg.shown_name(t["name"], t["tag"]), reg.shown_name(seen_name, seen_tag or None)
    where = ("id=%s AND edition=%s AND pending_name=%s AND COALESCE(pending_tag, '')=%s")
    params = (tid, settings.edition, seen_name, seen_tag)
    audit = admin_audit.guarded_stmt_request(
        request, "team_rename_confirm" if confirm else "team_rename_reject", f"team:{tid}",
        was, asked if confirm else None, table="lan_teams", where=where, where_params=params)
    if confirm:
        change = (f"UPDATE lan_teams SET name=pending_name, tag=pending_tag, pending_name=NULL, "
                  f"pending_tag=NULL, pending_name_at=NULL WHERE {where}", params)
    else:
        change = (f"UPDATE lan_teams SET pending_name=NULL, pending_tag=NULL, "
                  f"pending_name_at=NULL WHERE {where}", params)
    try:
        db.execute_all([reg.team_row_lock(tid), audit, change])
    except db.IntegrityError as e:
        if db.integrity_cause(e) != "name":
            raise
        raise HTTPException(409, f"A team called {seen_name!r} is already registered. "
                                 "Reject this rename, or rename the other team first.")
    edition = config.edition_name(settings)
    if confirm:
        msg = f"Your team is now **{asked}** for {edition}; staff confirmed the new name."
    else:
        msg = (f"Staff did not accept the new name **{asked}**; your team stays **{was}** "
               f"for {edition}. Ask them if you were not expecting this.")
    await run_in_threadpool(notify.notify_captains, [tid], msg)
    said = f"Renamed {was} to {asked}." if confirm else f"Kept the name {was}; the rename was turned down."
    return _back(request, f, said, True, here)


@router.post("/admin/registration/invite/resend", name="admin_invite_resend")
async def admin_invite_resend(request: Request):
    auth.require_admin(request)
    f = await request.form()
    # Accepting is refused once rosters close, so a new link could never be used.
    if not (rs := reg.roster_status())["open"]:
        return _back(request, f, f"No new link made: {rs['reason']}", False)
    rot = _rotate(parse.as_int(f.get("invite_id")), None)
    if rot is None:
        raise HTTPException(400, "That invite is no longer waiting.")
    raw, row, stmt = rot
    db.execute_all([stmt, admin_audit.stmt_request(
        request, "invite_resend", f"invite:{row['id']}", None,
        f"team:{row['team_id']} {row['label']}")])
    _flash(request, row["label"], _invite_url(request, raw))
    return _back(request, f, f"Made a new link for {row['label']}. The old one stops working.",
                 True, f"team-{row['team_id']}")


@router.post("/admin/registration/invite/remove", name="admin_invite_remove")
async def admin_invite_remove(request: Request):
    me = auth.require_admin(request)
    f = await request.form()
    iid = parse.as_int(f.get("invite_id"))
    row = db.query_one(
        "SELECT label, team_id FROM lan_invites WHERE id=%s AND edition=%s "
        "AND accepted_at IS NULL AND revoked_at IS NULL", (iid, settings.edition)) \
        if iid is not None else None
    if row is None:
        return _back(request, f, "Not done: that invite is no longer waiting.", False)
    db.execute_all([
        ("UPDATE lan_invites SET revoked_at=NOW(), revoked_by=%s WHERE id=%s "
         "AND accepted_at IS NULL AND revoked_at IS NULL", (int(me), iid)),
        admin_audit.stmt_request(request, "invite_remove", f"invite:{iid}",
                                 f"team:{row['team_id']} {row['label']}", None),
    ])
    return _back(request, f, f"Removed the invite {row['label']}. Its link stops working.",
                 True, f"team-{row['team_id']}")
