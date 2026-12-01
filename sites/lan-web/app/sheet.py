"""One guard for any text that ends up in a spreadsheet cell."""
from __future__ import annotations

# A spreadsheet evaluates a cell that leads with one of these; clan tags and
# publicly typed team names often do.
FORMULA_LEADS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v) -> str:
    """The value as text, with a leading apostrophe if it would run as a formula."""
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(FORMULA_LEADS) else s
