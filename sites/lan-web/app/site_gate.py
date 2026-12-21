"""The built WSDoD pages, served with the stats dataset withheld until it publishes.

The whole board is baked into the page as a JSON script block, and StaticFiles
ships a file byte-for-byte — so `stats_published` cannot hide anything from a
mount, and the CSS gate leaves the dataset one view-source away. These routes
are registered above the mounts and strip the bytes instead."""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from . import auth, seeding
from .config import settings

FLAG = "stats_published"
# Written by build_site.py from its OWNED map: {edition: [that edition's stats blocks]}.
MANIFEST = "assets/stats-blocks.json"


def gated_edition() -> str:
    """The edition the flag governs: whichever one LAN_EDITION names now. Past
    editions' boards are their published record and are never stripped."""
    return settings.edition


_manifest: dict[str, tuple[str, ...]] | None = None


def load_manifest(site_dir: Path) -> dict[str, tuple[str, ...]] | None:
    """None when the build wrote none or it does not parse; the strip then
    withholds every data block on the gated edition's pages."""
    try:
        raw = json.loads((Path(site_dir) / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    out = {}
    for ed, names in raw.items():
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            return None
        out[ed] = tuple(names)
    return out


def stats_blocks() -> tuple[str, ...] | None:
    """The gated edition's stats block ids, or None when the build did not say."""
    if _manifest is None:
        return None
    return _manifest.get(gated_edition())


# Deliberately the same shape the strip matches, so the check cannot disagree
# with it about what a block looks like.
_BLOCK = r'<script[^>]*\bid="%s"[^>]*>'
_JSON_BLOCK = re.compile(
    r'<script[^>]*\bid="([^"]+)"[^>]*\btype="application/json"[^>]*>.*?</script>\n?', re.S)
_EDITIONS = re.compile(r'(<script[^>]*\bid="editions"[^>]*>)(.*?)(</script>)', re.S)
_BODY = re.compile(r"<body[^>]*>")

_HEADERS = {
    # The gate turns on a session cookie, so a shared cache holding one variant
    # would hand a stripped page to staff or the dataset to the public.
    "Cache-Control": "private, no-store",
    "Vary": "Cookie",
}


class GateFailure(RuntimeError):
    """The strip did not take. Serving the page anyway is the fail-open bug."""


def _on_gated_page(html: str) -> bool:
    body = _BODY.search(html)
    return bool(body) and f'data-edition="{gated_edition()}"' in body.group(0)


def _unlisted(html: str) -> list[str]:
    """Without a manifest, every data block but #editions on a gated page."""
    if not _on_gated_page(html):
        return []
    return [m.group(0) for m in _JSON_BLOCK.finditer(html) if m.group(1) != "editions"]


def _drop_blocks(html: str) -> str:
    names = stats_blocks()
    if names is None:
        for block in _unlisted(html):
            html = html.replace(block, "", 1)
        return html
    for name in names:
        html = re.sub(_BLOCK % re.escape(name) + r".*?</script>\n?", "", html, flags=re.S)
    return html


def _survivor(html: str) -> str | None:
    names = stats_blocks()
    if names is None:
        left = _unlisted(html)
        return left[0] if left else None
    if not names:
        return None
    m = re.search(_BLOCK % ("(?:%s)" % "|".join(re.escape(b) for b in names)), html)
    return m.group(0) if m else None


def _close_edition_flag(html: str) -> str:
    """The page re-applies its own gate from #editions on load, so stripping the
    data without this leaves an empty board that reads as nobody scored."""
    def sub(m):
        try:
            eds = json.loads(m.group(2))
        except ValueError:
            return m.group(0)
        ed = eds.get("editions", {}).get(gated_edition())
        if not isinstance(ed, dict) or "statsPublished" not in ed:
            return m.group(0)
        ed["statsPublished"] = False
        return m.group(1) + json.dumps(eds, ensure_ascii=False, separators=(",", ":")) + m.group(3)
    return _EDITIONS.sub(sub, html)


def _close_body_flag(html: str) -> str:
    """Readers without JS get the same page — the CSS gate keys off this."""
    def sub(m):
        tag = m.group(0)
        if f'data-edition="{gated_edition()}"' not in tag:
            return tag
        return tag.replace('data-stats="on"', 'data-stats="off"')
    return _BODY.sub(sub, html, count=1)


def _verify(html: str) -> None:
    left = _survivor(html)
    if left:
        raise GateFailure(f"stats block survived the strip: {left[:80]}")
    m = _EDITIONS.search(html)
    if m:
        try:
            ed = json.loads(m.group(2)).get("editions", {}).get(gated_edition()) or {}
        except ValueError:
            ed = {}
        if ed.get("statsPublished"):
            raise GateFailure("#editions still publishes the board")
    body = _BODY.search(html)
    if body and f'data-edition="{gated_edition()}"' in body.group(0) \
            and 'data-stats="on"' in body.group(0):
        raise GateFailure("body still carries data-stats=on")


def withhold(html: str) -> str:
    """The page minus its stats dataset, or GateFailure — never a page that only
    looks stripped."""
    out = _close_body_flag(_close_edition_flag(_drop_blocks(html)))
    _verify(out)
    return out


_UPLOAD_BLOCK = re.compile(r"[ \t]*<!--upload-forms-->.*?<!--/upload-forms-->\r?\n?", re.S)
# A build from before the block was marked still carries the two forms themselves.
_UPLOAD_FORM = re.compile(r'<form[^>]*\bid="(?:photo|demo)-form"[^>]*>.*?</form>', re.S)


def _past_edition_page(html: str) -> bool:
    body = _BODY.search(html)
    m = body and re.search(r'\bdata-edition="([^"]+)"', body.group(0))
    return bool(m) and m.group(1) != gated_edition()


def drop_past_uploads(html: str) -> str:
    """A finished edition's page without its upload forms: an upload files into
    the running edition, so offering one on an archive files it under the wrong event."""
    if not _past_edition_page(html):
        return html
    return _UPLOAD_FORM.sub("", _UPLOAD_BLOCK.sub("", html))


_cache: dict[tuple[str, bool, str], tuple[tuple[int, int], bytes]] = {}


def page_bytes(path: Path, gated: bool) -> bytes:
    """Memoized on the file's stamp and the gate state, so a rebuild or a publish
    flip invalidates and a request does not."""
    key = (str(path), gated, gated_edition())
    st = path.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    raw = path.read_text(encoding="utf-8")
    raw = drop_past_uploads(raw)
    out = (withhold(raw) if gated else raw).encode("utf-8")
    _cache[key] = (stamp, out)
    return out


def is_gated(request: Request) -> bool:
    """Staff read an unpublished board; everyone else waits. Fails closed — a DB
    blip serves the public page, never the dataset."""
    try:
        published = seeding.is_published(FLAG, gated_edition())
    except Exception:
        published = False
    if published:
        return False
    try:
        return not auth.is_admin(request)
    except Exception:
        return True


def _handler(path: Path):
    def page(request: Request):
        try:
            body = page_bytes(path, is_gated(request))
        except GateFailure:
            return PlainTextResponse("This page is temporarily unavailable.",
                                     status_code=503, headers=_HEADERS)
        return HTMLResponse(body, headers=_HEADERS)
    return page


def entry_urls(path: Path, site_dir: Path) -> list[str]:
    """Both URLs an html=True mount answers a page on — the file and, for an
    index, the directory it stands for."""
    rel = path.relative_to(site_dir).as_posix()
    urls = ["/" + rel]
    if path.name == "index.html":
        urls.append("/" + rel[: -len("index.html")])
    return urls


def register(app: FastAPI, site_dir: Path, mount: str, at_root: bool) -> None:
    """Every HTML entry point the mounts would otherwise serve. One missed path
    is a way around the gate, so this walks the tree rather than listing paths —
    at startup, so a rebuild that adds a page or changes the manifest needs a
    restart to be covered."""
    global _manifest
    _manifest = load_manifest(site_dir)
    prefixes = [mount.rstrip("/")]
    if at_root:
        prefixes.append("")
    # "*.html*", not "*.html": a deploy backup left in the docroot
    # (index.html.bak-…) is a second, ungated copy of the same page, and
    # StaticFiles serves any file it finds.
    for path in sorted(site_dir.rglob("*.html*")):
        for url in entry_urls(path, site_dir):
            for prefix in prefixes:
                app.add_api_route(
                    prefix + url, _handler(path), methods=["GET"],
                    response_class=HTMLResponse, include_in_schema=False,
                    name=f"wsdod_page:{prefix}{url}",
                )
