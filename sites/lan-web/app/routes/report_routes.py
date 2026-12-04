"""Match report pages: box score, weapons and duels for one match.

The visibility rule lives in the report queries, so a report this viewer may
not see is never read. Staff see unreleased batches as a preview. The public
sees released batches; for the current edition, only once stats_published is
on. A past edition's released reports stay public."""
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
    staff, published = match_reports.access(request)
    rows = match_reports.listing(staff, published)
    days: dict = {}
    for r in rows:
        days.setdefault(r["day"], []).append(r)
    return templates.TemplateResponse(
        request, "match_report_index.html",
        {"days": days, "is_staff": staff, "published": published,
         "held": match_reports.held() if staff else []},
        headers=_HEADERS)


def _render(request: Request, match_key: str, section: str):
    staff, published = match_reports.access(request)
    row = match_reports.report_row(match_key.strip(), staff, published)
    if not row:
        raise HTTPException(404, _HIDDEN)
    ctx = match_reports.page(row)
    ctx.update(section=section, is_staff=staff, published=published,
               preview=not match_reports.publicly_visible(row, published))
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
