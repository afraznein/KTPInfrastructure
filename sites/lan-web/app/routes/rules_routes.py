"""The rules editor: any staff can read it and its change log; master staff save.

One form per section. A save writes the section and one staff-log row per
changed rule in one transaction, and is refused if someone else saved since the
form was opened."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from .. import auth, common, parse, rules_text
from ..config import edition_name, settings
from ..templating import templates

router = APIRouter()


def _page(request: Request, status_code: int = 200, error: str | None = None, open_anchor=None,
          posted=None, unsaved=None):
    doc, version = rules_text.load(settings.edition)
    ctx = common.base_ctx(request, "admin")
    ctx.update(doc=doc, version=version, can_edit=auth.is_master_admin(request),
               history=rules_text.history(settings.edition), error=error,
               saved=request.query_params.get("saved"),
               open_anchor=open_anchor or request.query_params.get("s"),
               edition_label=edition_name(), body_max=rules_text.BODY_MAX,
               title_max=rules_text.TITLE_MAX, no_max=rules_text.NO_MAX,
               posted=posted or {}, unsaved=unsaved or [])
    return templates.TemplateResponse(request, "admin_rules.html", ctx, status_code=status_code)


def _typed(form) -> list[tuple[str, str]]:
    """What a refused form held, as (label, text), so nothing typed is lost."""
    out = [("Title", form.get("title") or "")]
    i = 0
    while f"body_{i}" in form:
        out.append((f"Rule {form.get(f'no_{i}') or '?'}", form.get(f"body_{i}") or ""))
        i += 1
    if form.get("body_new"):
        out.append((f"New rule {form.get('no_new') or '?'}", form.get("body_new")))
    return out


@router.get("/admin/rules", name="admin_rules")
def admin_rules(request: Request):
    auth.require_admin(request)
    return _page(request)


@router.post("/admin/rules/section", name="admin_rules_save")
async def admin_rules_save(request: Request):
    auth.require_master_admin(request)
    f = await request.form()
    anchor = (f.get("anchor") or "").strip()
    base = parse.as_int(f.get("version"))
    doc, version = rules_text.load(settings.edition)
    if base is None or base != version:
        return _page(request, 409, "Someone saved the rules after you opened this page, so nothing was "
                                   "saved. The section below is the latest text; what you typed is under it "
                                   "to copy back in.", open_anchor=anchor, unsaved=_typed(f))
    try:
        new_doc, changes = rules_text.apply_section(doc, anchor, f)
    except rules_text.EditError as e:
        return _page(request, 400, str(e), open_anchor=anchor, posted=dict(f))
    target = str(request.url_for("admin_rules"))
    if not changes:
        return RedirectResponse(f"{target}?saved=same&s={anchor}#{anchor}", status_code=303)
    try:
        rules_text.save(request, settings.edition, base, new_doc, changes)
    except rules_text.Stale:
        return _page(request, 409, "Someone saved the rules at the same moment, so nothing was saved. "
                                   "The section below is the latest text; what you typed is under it "
                                   "to copy back in.", open_anchor=anchor, unsaved=_typed(f))
    return RedirectResponse(f"{target}?saved={len(changes)}&s={anchor}#{anchor}", status_code=303)
