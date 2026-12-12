"""Staff insights: registration funnel, stalled registrations and daily traffic."""
from fastapi import APIRouter, Request

from .. import auth, common, insights
from ..config import edition_name
from ..templating import templates

router = APIRouter()


@router.get("/admin/insights", name="admin_insights")
def admin_insights(request: Request):
    auth.require_admin(request)
    teams = insights.team_rows()
    invites = insights.invite_rows()
    traffic = insights.load_traffic()
    rows = traffic["rows"]
    ctx = common.base_ctx(request, "admin")
    ctx.update(
        stats_edition=edition_name(),
        funnel=insights.funnel(teams, invites),
        stalled=insights.stalled(teams, invites),
        stale_hours=insights.STALE_HOURS,
        hours=insights.hours_text,
        traffic=traffic,
        week=insights.week(rows) if rows else None,
        spark=insights.sparkline([int(r.get("visitors", 0)) for r in rows]),
        days=list(reversed(rows)),
    )
    return templates.TemplateResponse(request, "admin_insights.html", ctx)
