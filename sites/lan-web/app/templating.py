"""Shared Jinja2 template environment."""
from pathlib import Path

from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from markupsafe import Markup

from . import auth, caching, config, security, terms

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))

_render = templates.TemplateResponse


def _render_with_policy(request, *args, **kwargs):
    # Rendered pages only: the static WSDoD site is not ours to police from here.
    response = _render(request, *args, **kwargs)
    security.apply_page_headers(request, response)
    return response


templates.TemplateResponse = _render_with_policy

_url_for = templates.env.globals["url_for"]


@pass_context
def _url_for_versioned(context, name, /, **path_params):
    # The content hash in the query is what lets a static file be cached for a year.
    url = _url_for(context, name, **path_params)
    v = caching.asset_version(path_params.get("path", "")) if name == "static" else None
    return url.include_query_params(v=v) if v else url


templates.env.globals["url_for"] = _url_for_versioned
templates.env.globals["csp_nonce"] = security.nonce


def css_url(value) -> Markup:
    """A CSS url() for a <style> block, where HTML escaping does not apply.
    Escaping "<" keeps a value from closing the element."""
    s = str(value)
    for ch, esc in (("\\", "\\\\"), ('"', '\\"'), ("\n", "\\a "), ("\r", "\\d "),
                    ("\f", "\\c "), ("<", "\\3c ")):
        s = s.replace(ch, esc)
    return Markup(f'url("{s}")')


def css_num(value, default) -> Markup:
    """A number for a <style> block; anything else falls back to the default."""
    try:
        n = float(value or default)
    except (TypeError, ValueError):
        n = float(default)
    return Markup(f"{n:g}")


# Globals, not filters: the static build compiles this footer in an env of its own.
templates.env.globals["css_url"] = css_url
templates.env.globals["css_num"] = css_num


def team_cap():
    """The configured team cap, or None for no cap (also before the setting exists)."""
    return terms.of(config.settings).team_cap


def registration_enabled() -> bool:
    """Whether the registration pages belong in the event nav. The same switch
    that opens sign-ups, so they appear only once staff have turned it on."""
    return terms.of(config.settings).registration_enabled


def event_phase(now=None) -> str:
    """Which call to action the header carries: "event" from the first day through
    the last, "results" after it, "register" while sign-ups are open, else nothing.
    Read from the edition's dates and the registration switch; a read failure
    hides the button rather than the page."""
    import datetime
    from . import common, registration
    try:
        start = registration.event_starts_at()
        ed = terms.edition_record(config.settings.edition)
        now = now or datetime.datetime.now(datetime.timezone.utc)
        if start is not None and now >= start:
            end = ed.ends_on or ed.starts_on
            tz = common.event_tz(ed.timezone or getattr(config.settings, "timezone", ""))
            return "event" if now.astimezone(tz).date() <= end else "results"
        return "register" if registration_enabled() else ""
    except Exception:
        return ""


def dm_bot_configured() -> bool:
    """Whether captain DMs can be sent at all; without the token every one is a no-op."""
    return bool(getattr(config.settings, "discord_bot_token", ""))


def calendar_ready() -> bool:
    """Whether the .ics feeds have anything to serve. Until the edition's dates are
    recorded they answer 404, so the pages do not offer them."""
    from . import ics
    try:
        return ics.days() is not None
    except Exception:
        return False


def first_match_line() -> str:
    """When Round 1 starts, or "" while there are no dates to say it with."""
    from . import weekend
    return weekend.first_match_line()


def page_url(request) -> str:
    from . import common
    return common.page_url(request)


def webcal(url: str) -> str:
    """A feed URL as a calendar subscription: the same address on the webcal scheme."""
    scheme, sep, rest = str(url).partition("://")
    return f"webcal://{rest}" if sep and scheme in ("http", "https") else str(url)


templates.env.filters["webcal"] = webcal
templates.env.globals["team_cap"] = team_cap
templates.env.globals["page_url"] = page_url
templates.env.globals["dm_bot_configured"] = dm_bot_configured
templates.env.globals["registration_enabled"] = registration_enabled
templates.env.globals["event_phase"] = event_phase
templates.env.globals["calendar_ready"] = calendar_ready
templates.env.globals["first_match_line"] = first_match_line
templates.env.globals["edition_name"] = lambda: config.edition_name()
templates.env.globals["edition_key"] = lambda: config.edition()
templates.env.globals["is_master_admin"] = auth.is_master_admin
# The invite the static home page links, so both halves of the site send people to one server.
templates.env.globals["wsdod_discord"] = "https://discord.gg/bDw2NmEFj2"
