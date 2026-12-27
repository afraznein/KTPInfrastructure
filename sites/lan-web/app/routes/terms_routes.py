"""Master staff set the registration terms and the edition record here.

Every changed value is written with its staff-log row in one transaction, and
a save that changes nothing writes nothing."""
import datetime
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import admin_audit, admin_registration_view, auth, common, db, seeding, terms
from .. import registration as reg
from ..templating import templates

router = APIRouter()


def _local(dt: datetime.datetime | None, tz) -> str:
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M") if dt else ""


def _closes_shown(raw: str, tz) -> str:
    """A stored close date as the form takes it back."""
    if not raw or raw == terms.NO_CLOSE:
        return raw
    try:
        return _local(datetime.datetime.fromisoformat(raw), tz)
    except ValueError:
        return raw


def _format_misfit() -> str:
    """The warning for dates that cannot hold the edition's weekend format, or ''."""
    from .. import event_format, ics
    try:
        return event_format.misfit(ics.days())
    except Exception:
        return ""


def _page(request: Request, status_code: int = 200, errors=(), term_form=None, edition_form=None):
    ed = reg.settings.edition
    tz = common.event_tz()
    stored = terms.stored(ed)
    record = terms.edition_record(ed)
    if term_form is None:
        term_form = dict(stored or {})
        term_form["closes"] = _closes_shown(term_form.get("closes", ""), tz)
    if edition_form is None:
        edition_form = {
            "name": record.name, "starts_on": record.starts_on or "", "ends_on": record.ends_on or "",
            "venue_name": record.venue_name, "venue_address": record.venue_address,
            "timezone": record.timezone, "map_pool": "\n".join(record.map_pool),
            "server_count": record.server_count or "",
            "rosters_lock_at": _local(record.rosters_lock_at, tz)}
    ctx = common.base_ctx(request, "admin")
    ctx.update(reg=reg.status(), defaults=terms.env_defaults(reg.settings), unreadable=stored is None,
               term_form=term_form, edition_form=edition_form, record=record, errors=list(errors),
               zone=getattr(tz, "key", None) or tz.tzname(None),
               saved=request.query_params.get("saved"), limits=terms,
               when=admin_registration_view.when, format_misfit=_format_misfit())
    return templates.TemplateResponse(request, "admin_terms.html", ctx, status_code=status_code)


@router.get("/admin/terms", name="admin_terms")
def admin_terms(request: Request):
    auth.require_master_admin(request)
    return _page(request)


MANY_SERVERS = 20


def _odd_terms() -> list[str]:
    """Saved terms that contradict each other or the dates. Staff may mean them, so they only read this."""
    out, now = [], reg.terms()
    if 0 < now.roster_max < reg.min_roster():
        out.append(f"roster max {now.roster_max} is below the {reg.min_roster()} a team needs")
    out += _odd_dates("registration closes", reg.closes_at())
    return out


def _odd_edition(new: dict, typed_maps: str) -> list[str]:
    out = _odd_dates("rosters lock", new["rosters_lock_at"])
    if (new["server_count"] or 0) > MANY_SERVERS:
        out.append(f"{new['server_count']} servers is a lot for one event")
    pool = [m for m in (new["map_pool"] or "").split(",") if m]
    if len(pool) == 1:
        out.append("the map pool holds only one map")
    typed = re.split(r"[\s,]+", typed_maps.strip().lower())
    twice = [m for m in pool if typed.count(m) > 1]
    if twice:
        out.append(f"{common.listed(twice)} was listed more than once and is kept once")
    return out


def _odd_dates(what: str, at) -> list[str]:
    last = terms.edition_record(reg.settings.edition).ends_on
    if not at or not last:
        return []
    if at.tzinfo is None:
        at = at.replace(tzinfo=datetime.timezone.utc)
    return [f"{what} after the event's last day"] if at.astimezone(common.event_tz()).date() > last else []


def _done(request: Request, what: str, check: list[str] = ()) -> RedirectResponse:
    if check:
        common.say(request, f"Saved. Check: {'; '.join(check)}.", ok=False)
    return RedirectResponse(str(request.url_for("admin_terms")) + f"?saved={what}", status_code=303)


@router.post("/admin/terms/registration", name="admin_terms_save")
async def admin_terms_save(request: Request):
    auth.require_master_admin(request)
    f = await request.form()
    ed = reg.settings.edition
    new, errors = terms.parse_terms(f, common.event_tz())
    if errors:
        return _page(request, 400, errors, term_form={n: f.get(n) or "" for n in terms.TERM_NAMES})
    was = terms.stored(ed)
    if was is None:
        raise HTTPException(503, "The current terms could not be read, so nothing was saved.")
    stmts = []
    for name in terms.TERM_NAMES:
        old = was.get(name, "")
        if new[name] == old:
            continue
        k = terms.key(ed, name)
        stmts.append(seeding.set_setting_stmt(k, new[name]))
        stmts.append(admin_audit.stmt_request(request, "terms_set", f"setting:{k}",
                                              old or None, new[name] or None))
    if stmts:
        db.execute_all(stmts)
    return _done(request, "terms" if stmts else "same", _odd_terms() if stmts else [])


VETO_HOLDS_POOL = ("The map pool cannot change once a veto has started this edition: every veto is "
                   "replayed against the pool. Reset those vetoes on the veto page first.")

_UPSERT = (
    f"INSERT INTO lan_editions (edition, {', '.join(terms.EDITION_COLUMNS)}) "
    f"VALUES (%s, {', '.join(['%s'] * len(terms.EDITION_COLUMNS))}) ON DUPLICATE KEY UPDATE "
    + ", ".join(f"{c}=VALUES({c})" for c in terms.EDITION_COLUMNS))


@router.post("/admin/terms/edition", name="admin_edition_save")
async def admin_edition_save(request: Request):
    auth.require_master_admin(request)
    f = await request.form()
    ed = reg.settings.edition
    new, errors = terms.parse_edition(f, common.event_tz())
    if errors:
        return _page(request, 400, errors,
                     edition_form={c: f.get(c) or "" for c in terms.EDITION_COLUMNS})
    try:
        was = terms.stored_edition_values(terms.edition_record(ed, strict=True))
    except Exception:
        raise HTTPException(503, "The edition record could not be read, so nothing was saved.")
    changed = [c for c in terms.EDITION_COLUMNS if new[c] != was[c]]
    if not changed:
        return _done(request, "same")
    if "map_pool" in changed:
        # Veto state is the step log replayed against the pool's size, so a new pool rewrites them.
        try:
            vetoed = db.query_one("SELECT 1 AS v FROM lan_veto WHERE edition=%s LIMIT 1", (ed,))
        except Exception:
            raise HTTPException(503, "Could not check for vetoes, so nothing was saved.")
        if vetoed:
            return _page(request, 400, [VETO_HOLDS_POOL],
                         edition_form={c: f.get(c) or "" for c in terms.EDITION_COLUMNS})
    stmts = [(_UPSERT, (ed, *(new[c] for c in terms.EDITION_COLUMNS)))]
    stmts += [admin_audit.stmt_request(request, "edition_set", f"edition:{ed}:{c}", was[c], new[c])
              for c in changed]
    db.execute_all(stmts)
    return _done(request, "edition", _odd_edition(new, f.get("map_pool") or ""))
