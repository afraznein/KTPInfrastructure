"""Shared Jinja2 template environment."""
from pathlib import Path

from fastapi.templating import Jinja2Templates

from . import config

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


def team_cap():
    """The configured team cap, or None for no cap (also before the setting exists)."""
    return getattr(config.settings, "team_cap", None)


templates.env.globals["team_cap"] = team_cap
