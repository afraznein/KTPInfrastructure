"""Match report pages: box score, weapons and duels for one match.

Every handler asks match_reports.access() first and 404s on None, before
anything is read, so an unpublished report is never one query away. Staff see
unreleased batches as a preview; the public sees released ones once
stats_published is on."""
from fastapi import APIRouter, HTTPException, Request

from .. import match_reports
from ..templating import templates

router = APIRouter()

_HEADERS = {
    # Staff and the public get different answers on the same URL.
    "Cache-Control": "private, no-store",
    "Vary": "Cookie",
}
_HIDDEN = "No such report."


@router.get("/reports/", name="match_reports_index", include_in_schema=False)
def reports_index(request: Request):
    seen = match_reports.access(request)
    if seen is None:
        raise HTTPException(404, _HIDDEN)
    staff, published = seen
    rows = match_reports.listing(include_unreleased=staff)
    days: dict = {}
    for r in rows:
        days.setdefault(r["day"], []).append(r)
    return templates.TemplateResponse(
        request, "match_report_index.html",
        {"days": days, "is_staff": staff, "published": published},
        headers=_HEADERS)


def _render(request: Request, match_key: str, section: str):
    seen = match_reports.access(request)
    if seen is None:
        raise HTTPException(404, _HIDDEN)
    staff, published = seen
    row = match_reports.report_row(match_key.strip(), include_unreleased=staff)
    if not row:
        raise HTTPException(404, _HIDDEN)
    ctx = match_reports.page(row)
    ctx.update(section=section, is_staff=staff, published=published,
               preview=not (published and ctx["released"]))
    return templates.TemplateResponse(request, "match_report.html", ctx,
                                      headers=_HEADERS)


@router.get("/reports/{match_key}/", name="match_report_box", include_in_schema=False)
def report_box(request: Request, match_key: str):
    return _render(request, match_key, "box")


@router.get("/reports/{match_key}/weapons/", name="match_report_weapons",
            include_in_schema=False)
def report_weapons(request: Request, match_key: str):
    return _render(request, match_key, "weapons")


@router.get("/reports/{match_key}/duels/", name="match_report_duels",
            include_in_schema=False)
def report_duels(request: Request, match_key: str):
    return _render(request, match_key, "duels")
