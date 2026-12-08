"""Match report pages: box score, weapons and duels for one match.

The visibility rule lives in the report queries, so a report this viewer may
not see is never read. Staff see unreleased batches as a preview. The public
sees released batches; for the current edition, only once stats_published is
on. A past edition's released reports stay public."""
from fastapi import APIRouter, HTTPException, Request

from .. import common, config, demos, match_reports, report_stats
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
        {**common.nav_ctx(request), "days": days, "is_staff": staff, "published": published,
         "held": match_reports.held() if staff else [],
         "batches": match_reports.batches() if staff else [],
         "notes": match_reports.report_notes() if staff else {}},
        headers=_HEADERS)


@router.get("/stats", name="lan_stats", include_in_schema=False)
def stats_page(request: Request, edition: str = "", sort: str = "kills"):
    """The player leaderboard, pooled from the reports this viewer may see."""
    staff, published = match_reports.access(request)
    ed = report_stats.edition_or_current(edition)
    try:
        report_rows = report_stats.rows(ed, staff, published)
        board = report_stats.pool(report_rows)
        failed = False
    except Exception:
        report_rows, board, failed = [], report_stats.pool([]), True
    sort = sort if sort in report_stats.SORTS else "kills"
    return templates.TemplateResponse(
        request, "stats.html",
        {**common.nav_ctx(request), "board": board, "players": report_stats.ordered(board["players"], sort), "sort": sort,
         "edition": ed, "is_staff": staff,
         "edition_label": (config.edition_name() if ed == config.edition()
                           else config.edition_label(ed)),
         "published": published, "failed": failed, "labels": report_stats.LABELS,
         "preview": staff and any(not match_reports.publicly_visible(
             {"released_at": r["released_at"], "edition": ed}, published) for r in report_rows)},
        headers=_HEADERS)


def _render(request: Request, match_key: str, section: str):
    staff, published = match_reports.access(request)
    row = match_reports.report_row(match_key.strip(), staff, published)
    if not row:
        raise HTTPException(404, _HIDDEN)
    ctx = {**common.nav_ctx(request), **match_reports.page(row)}
    ctx.update(section=section, is_staff=staff, published=published,
               preview=not match_reports.publicly_visible(row, published))
    ctx["linked"] = bool(row.get("schedule_id") or row.get("bracket_id"))
    ctx["series"] = bool(row.get("bracket_id")) and not row.get("schedule_id")
    try:
        ctx["demos"] = demos.for_report(row["edition"], row.get("schedule_id"), row.get("bracket_id"))
        ctx["demos_failed"] = False
    except Exception:
        ctx["demos"], ctx["demos_failed"] = [], True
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
