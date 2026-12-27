"""The public announcements list and the staff forms that keep it."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse

from .. import admin_audit, announcements, auth, common, config, db, notify, parse
from ..config import edition
from ..templating import templates

router = APIRouter()


def _page(request: Request, status_code: int = 200, **extra):
    ctx = common.base_ctx(request, "announcements")
    ctx["posts"] = announcements.recent()
    ctx.update(editing=None, error="", draft={"title": "", "body": ""},
               title_max=announcements.TITLE_MAX, body_max=announcements.BODY_MAX,
               crosspost_configured=bool(config.settings.discord_webhook_url),
               crosspost_result=request.query_params.get("dw"))
    ctx.update(extra)
    return templates.TemplateResponse(request, "announcements.html", ctx, status_code=status_code)


def discord_text(title: str, body: str, url: str, limit: int = 1900) -> str:
    """The post as Discord shows it: typed text escaped, cut to fit one message
    with room for the announce prefix, and the link kept whole."""
    head, tail = f"**{notify.md(title)}**\n", f"\n{url}"
    room = limit - len(head) - len(tail) - 1
    out, used = [], 0
    for ch in body:
        e = notify.md(ch)
        if used + len(e) > room:
            out.append("\u2026")
            break
        out.append(e)
        used += len(e)
    return head + "".join(out) + tail


def _post_or_404(post_id: int) -> dict:
    row = announcements.get(post_id)
    if not row:
        raise HTTPException(404, "No such announcement.")
    return row


@router.get("/announcements", name="announcements")
def announcements_page(request: Request):
    editing = None
    raw = request.query_params.get("edit")
    if raw and auth.is_admin(request):
        post_id = parse.as_int(raw)
        editing = announcements.get(post_id) if post_id else None
    if editing:
        return _page(request, editing=editing["id"],
                     draft={"title": editing["title"], "body": editing["body"]})
    return _page(request)


@router.get("/news", include_in_schema=False)
def news_redirect(request: Request):
    """The header labels the page News, so its address is a reasonable guess."""
    return RedirectResponse(request.url_for("announcements").path, status_code=301)


def _already_posted(title: str, body: str) -> bool:
    return db.query_one("SELECT id FROM lan_announcements WHERE edition=%s AND title=%s AND body=%s LIMIT 1",
                        (edition(), title, body)) is not None


@router.post("/admin/announcements/add", name="announcement_add")
async def announcement_add(request: Request):
    actor = auth.require_admin(request)
    f = await request.form()
    title, body, error = announcements.clean(f.get("title"), f.get("body"))
    if error:
        return _page(request, 400, error=error, draft={"title": title, "body": body})
    if not f.get("confirmed") and _already_posted(title, body):
        return _page(request, 409, draft={"title": title, "body": body}, ask=common.ask(
            f"A post called {title} with the same text is already up. Post it again?", "Post it again",
            request.url_for("announcement_add"), request.url_for("announcements"),
            {"title": title, "body": body, "crosspost": f.get("crosspost") or ""}))
    db.execute_all([
        ("INSERT INTO lan_announcements (edition, title, body, posted_at, posted_by) "
         "VALUES (%s, %s, %s, %s, %s)",
         (edition(), title, body, announcements.utc_now(), int(actor))),
        admin_audit.stmt_request(request, "announcement_add", f"announcement:{title}",
                                 None, announcements.as_logged(title, body)),
    ])
    common.say(request, f"Posted: {title}.")
    target = str(request.url_for("announcements"))
    if f.get("crosspost") and config.settings.discord_webhook_url:
        ok = await run_in_threadpool(notify.post_announcement,
                                     discord_text(title, body,
                                                  common.discord_url(request, "announcements")))
        target += "?dw=ok" if ok else "?dw=fail"
    return RedirectResponse(target, status_code=303)


@router.post("/admin/announcements/{post_id}/edit", name="announcement_edit")
async def announcement_edit(request: Request, post_id: int):
    auth.require_admin(request)
    was = _post_or_404(post_id)
    f = await request.form()
    title, body, error = announcements.clean(f.get("title"), f.get("body"))
    if error:
        return _page(request, 400, error=error, editing=post_id,
                     draft={"title": title, "body": body})
    # A re-save of the same words is not an edit: no "edited" stamp, no log row.
    if (title, body) != (was["title"], was["body"]):
        db.execute_all([
            ("UPDATE lan_announcements SET title=%s, body=%s, edited_at=%s "
             "WHERE id=%s AND edition=%s",
             (title, body, announcements.utc_now(), post_id, edition())),
            admin_audit.stmt_request(request, "announcement_edit", f"announcement:{post_id}",
                                     announcements.as_logged(was["title"], was["body"]),
                                     announcements.as_logged(title, body)),
        ])
        return common.done(request, "announcements", f"Saved the changes to {title}.")
    return common.done(request, "announcements", "Nothing changed: the post already reads that way.")


@router.post("/admin/announcements/{post_id}/delete", name="announcement_delete")
def announcement_delete(request: Request, post_id: int):
    auth.require_admin(request)
    was = _post_or_404(post_id)
    db.execute_all([
        ("DELETE FROM lan_announcements WHERE id=%s AND edition=%s", (post_id, edition())),
        admin_audit.stmt_request(request, "announcement_delete", f"announcement:{post_id}",
                                 announcements.as_logged(was["title"], was["body"]), None),
    ])
    return common.done(request, "announcements", f"Deleted {was['title']}.")
