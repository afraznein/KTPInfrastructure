"""The sponsor logo strip on lan-web's pages.

The static site's build validates sponsors/<edition>.json, inlines each logo,
and writes the result to dist/assets/sponsors/<edition>.json. This only reads
that copy, so the two sites cannot disagree about who is listed.
"""
import json
from pathlib import Path

from . import config
from .templating import templates

_cache: dict = {}


def _read(path: Path) -> list[dict]:
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return []
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        entries = []
    if not isinstance(entries, list):
        entries = []
    _cache[path] = (mtime, entries)
    return entries


def for_edition(site_dir: str, edition: str) -> list[dict]:
    if not site_dir:
        return []
    return _read(Path(site_dir) / "assets" / "sponsors" / f"{edition}.json")


def logos() -> list[dict]:
    """Sponsors of the configured edition that have a logo; empty hides the strip."""
    out = []
    for s in for_edition(config.settings.site_dir, config.settings.edition):
        if not (isinstance(s, dict) and s.get("name")
                and str(s.get("logo") or "").startswith("data:image/")):
            continue
        link = s.get("link")
        out.append(dict(s, link=link if str(link or "").startswith("https://") else None))
    return out


templates.env.globals["sponsor_logos"] = logos
