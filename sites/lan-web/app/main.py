"""WSDoD LAN web service — app entry.

Run (dev):  uvicorn app.main:app --reload --port 8099
Production serves the site at the domain root, so LAN_WEB_ROOT_PATH stays empty."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import caching, errors, legacy_editions, security, site_gate, source_tags, uploads
from .routes import report_routes, rules_routes, terms_routes
from .config import edition_label, secret_key_problem, settings
from .routes import (admin_routes, api_routes, auth_routes, bracket_routes,
                     checkin_routes, demo_routes, extras_routes, free_agent_routes,
                     mappoll_routes, match_routes, placements_routes, poll_routes, public,
                     registration_routes, schedule_routes, stations_routes, steam_routes,
                     veto_routes)
from .routes import announcement_routes, identity_routes, insights_routes, paid_routes

_key_problem = secret_key_problem(settings)
if _key_problem:
    # A forged cookie carrying a staff id is a full staff session, so do not serve at all.
    raise RuntimeError(f"lan-web refuses to start in production: {_key_problem}. "
                       "Set a random LAN_WEB_SECRET_KEY in the env file.")

for _spool_dir in (settings.photo_dir, settings.demo_dir):
    try:
        uploads.sweep_parts(_spool_dir)
    except OSError:
        pass

# From the environment only: no database is reachable at import.
app = FastAPI(title=f"WSDoD LAN {settings.edition_name or edition_label(settings.edition)}",
              root_path=settings.root_path)
errors.install(app)
app.add_middleware(security.NoSniffMiddleware)
app.add_middleware(legacy_editions.LegacyEditionRedirectMiddleware)
app.add_middleware(source_tags.SourceTagRedirectMiddleware)

# Session cookie carries the Discord identity + OAuth state. Secure-only in prod
# (TLS terminated at nginx); lax so the OAuth top-level redirect carries it back.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    https_only=settings.is_prod,
    same_site="lax",
)
# Added last so it runs outermost and sees the cookie the session middleware writes.
app.add_middleware(caching.CacheControlMiddleware)

app.mount(
    "/static",
    StaticFiles(directory=str(Path(__file__).resolve().parent / "static")),
    name="static",
)

# The rebuilt WSDoD site, served from this app rather than its own vhost so the
# session cookie, the OAuth callback and the upload endpoints stay same-origin.
# Unset in dev; the deploy points it at the built dist/.
if settings.site_dir and Path(settings.site_dir).is_dir():
    # Above both mounts, and above the /2026 one in particular: StaticFiles ships
    # the file byte-for-byte, so an HTML entry point it answers first hands out
    # the baked stats dataset whatever stats_published says.
    site_gate.register(app, Path(settings.site_dir), settings.site_mount,
                       settings.site_at_root)
    app.mount(
        settings.site_mount,
        StaticFiles(directory=settings.site_dir, html=True),
        name="wsdod_site",
    )

app.include_router(public.router)
app.include_router(auth_routes.router)
app.include_router(poll_routes.router)
app.include_router(mappoll_routes.router)
app.include_router(schedule_routes.router)
app.include_router(bracket_routes.router)
app.include_router(veto_routes.router)
app.include_router(stations_routes.router)
app.include_router(placements_routes.router)
app.include_router(checkin_routes.router)
app.include_router(demo_routes.router)
app.include_router(extras_routes.router)
app.include_router(api_routes.router)
app.include_router(registration_routes.router)
app.include_router(free_agent_routes.router)
app.include_router(steam_routes.router)
# Below site_gate.register, which owns the real /match/<slug>/ pages, and above
# the Mount("/") that would otherwise answer a raw key with a 404 of its own.
app.include_router(match_routes.router)
app.include_router(report_routes.router)
app.include_router(admin_routes.router)
app.include_router(insights_routes.router)
app.include_router(terms_routes.router)
app.include_router(rules_routes.router)
app.include_router(paid_routes.router)
app.include_router(identity_routes.router)
app.include_router(announcement_routes.router)

# The site at "/" as well as /2026, once LAN_SITE_AT_ROOT is set.
#
# ⚠️ MUST stay below every include_router above. Starlette matches routes in
# registration order and Mount("/") matches EVERY path, so mounting it with the
# /2026 block higher up silently swallows /api, /auth and /admin — the front
# page works while sign-in, uploads, voting and the admin panel all 404.
# Measured, not theorised: that ordering returns 404 for /api/photos while this
# one reaches the handler.
#
# /2026 stays mounted so already-shared links keep working.
if settings.site_at_root and settings.site_dir and Path(settings.site_dir).is_dir():
    app.mount(
        "/",
        StaticFiles(directory=settings.site_dir, html=True),
        name="wsdod_site_root",
    )
