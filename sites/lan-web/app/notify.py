"""Best-effort Discord notifications: DMs to team captains (e.g. "you're up on
Server 3"), announcement cross-posts to a channel webhook, and staff alerts
routed through the KTP Discord Relay.

DMs use a bot token (LAN_DISCORD_BOT_TOKEN) — the bot must share a guild with the
captain, which KTPAdminBot already does. No token set → silently no-ops. Network
or API failures are swallowed: a notification must never break a staff action.
A send that was tried and failed is recorded for the staff page instead."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from . import parse
from .config import settings

_API = "https://discord.com/api/v10"
_UA = "KTP-LAN/1.0 (+https://wsdod)"


_MARKDOWN = re.compile(r"([\\*_~`|>\[\]()#<:-])")


def md(text) -> str:
    """Typed text with Discord's markdown escaped, so a team name cannot become
    a masked link or a heading inside the bot's own message."""
    return _MARKDOWN.sub(r"\\\1", str(text or ""))


def _post(path: str, token: str, payload: dict) -> dict:
    req = urllib.request.Request(
        _API + path,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": _UA,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=6) as r:
        return json.loads(r.read().decode() or "{}")


def _dm(discord_id, content: str, token: str) -> None:
    chan = _post("/users/@me/channels", token, {"recipient_id": str(discord_id)})
    _post(f"/channels/{chan['id']}/messages", token, {"content": content})


def post_announcement(text: str) -> bool:
    """Cross-post the site-wide announcement to the Discord webhook. Returns True
    on delivery, False if unconfigured or the post failed. Never raises.

    allowed_mentions is pinned to the announce role alone, so staff text can never
    ping @everyone/@here by accident — the role ping is the only one that fires."""
    url = settings.discord_webhook_url
    if not url or not text:
        return False
    # A non-numeric id would 400 the whole post; degrade to no ping instead, so
    # "ROLE_ID=none" behaves like the documented empty off-switch.
    role = (settings.discord_announce_role_id or "").strip()
    if not parse.is_snowflake(role):
        role = ""
    prefix = f"<@&{role}> " if role else ""
    payload = {
        "content": f"{prefix}\U0001f4e3 **ANNOUNCEMENT** — {text}",
        "allowed_mentions": {"parse": [], "roles": [role] if role else []},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": _UA},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6):
            return True
    except Exception as e:
        _record_post_failure("webhook", None, text, e)
        return False


def relay_payload(channel_id: str, content: str, ping_user_id: str = "") -> dict:
    """Body for a KTP Discord Relay post.

    parse:[] is load-bearing — the content carries text a member typed, and this
    is what stops it firing @everyone/@here. Only the operator ping resolves."""
    ping = (ping_user_id or "").strip()
    if not parse.is_snowflake(ping):
        ping = ""
    # The relay keys this one camelCase; snake_case 400s with "channelId required".
    return {
        "channelId": str(channel_id),
        "content": content,
        "allowed_mentions": {"parse": [], "users": [ping] if ping else []},
    }


def post_relay(channel_id: str, content: str, ping_user_id: str = "") -> bool:
    """Post to a channel through the KTP Discord Relay. True on delivery, False
    if unconfigured or the post failed. Never raises.

    LAN_DISCORD_RELAY_URL already ends in /reply — appending it again 404s."""
    url = settings.discord_relay_url
    if not url or not channel_id or not content:
        return False
    req = urllib.request.Request(
        url,
        data=json.dumps(relay_payload(channel_id, content, ping_user_id)).encode(),
        headers={
            "Content-Type": "application/json",
            "User-Agent": _UA,
            "X-Relay-Auth": settings.discord_relay_auth,
        },
        method="POST",
    )
    # The relay forwards Discord's own status, so a 4xx raises here and reads as
    # undelivered — no need to sniff the body for an error object.
    try:
        with urllib.request.urlopen(req, timeout=6):
            return True
    except Exception as e:
        _record_post_failure("relay", channel_id, content, e)
        return False


def staff_alert(content: str) -> bool:
    """Tell staff in the registration alert channel. Never raises."""
    return post_relay(settings.registration_alert_channel_id, content)


def _refusal(exc) -> tuple:
    """(Discord's error code, its message) from a refused call, where it says."""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = json.loads(exc.read().decode() or "{}")
            return body.get("code"), str(body.get("message") or exc.code)[:160]
        except Exception:
            return None, f"HTTP {exc.code}"
    return None, type(exc).__name__[:160]


def _record_failure(discord_id, exc) -> None:
    code, detail = _refusal(exc)
    try:
        from . import db
        db.execute("INSERT INTO lan_dm_failures (discord_id, code, detail) VALUES (%s,%s,%s)",
                   (int(discord_id), code if isinstance(code, int) else None, detail))
    except Exception:
        pass


def _record_post_failure(route: str, channel_id, content, exc) -> None:
    code, detail = _refusal(exc)
    channel = str(channel_id or "").strip()
    try:
        from . import db
        db.execute("INSERT INTO lan_post_failures (route, channel_id, code, detail, excerpt) "
                   "VALUES (%s,%s,%s,%s,%s)",
                   (route, int(channel) if parse.is_snowflake(channel) else None,
                    code if isinstance(code, int) else None, detail, str(content or "")[:120]))
    except Exception:
        pass


def recent_post_failures(hours: int = 48) -> list[dict]:
    """Channel posts that failed lately, newest first. Empty if the table cannot be read."""
    try:
        from . import db
        return db.query_all(
            "SELECT route, channel_id, code, detail, excerpt, failed_at FROM lan_post_failures "
            "WHERE failed_at > NOW() - INTERVAL %s HOUR ORDER BY id DESC LIMIT 100", (int(hours),))
    except Exception:
        return []


def recent_failures(hours: int = 48) -> list[dict]:
    """DMs Discord refused lately, newest first. Empty if the table cannot be read."""
    try:
        from . import db
        return db.query_all(
            "SELECT discord_id, code, detail, failed_at FROM lan_dm_failures "
            "WHERE failed_at > NOW() - INTERVAL %s HOUR ORDER BY id DESC LIMIT 100", (int(hours),))
    except Exception:
        return []


def last_failure(discord_id, hours: int = 48) -> dict | None:
    """This person's most recent refused DM inside the window, or None. Never raises."""
    try:
        from . import db
        return db.query_one(
            "SELECT code, detail, failed_at FROM lan_dm_failures WHERE discord_id=%s "
            "AND failed_at > NOW() - INTERVAL %s HOUR ORDER BY id DESC LIMIT 1",
            (int(discord_id), int(hours)))
    except Exception:
        return None


def notify_user(discord_id, content: str) -> bool:
    """DM one person. False when no bot token is set or the DM failed; a failed
    send is recorded for the staff page. Never raises."""
    token = settings.discord_bot_token
    if not token or not discord_id:
        return False
    try:
        _dm(discord_id, content, token)
        return True
    except Exception as e:
        _record_failure(discord_id, e)
        return False


def notify_users(discord_ids, content: str) -> int:
    """DM each person once. Returns how many were sent. Never raises."""
    sent = 0
    for did in dict.fromkeys(d for d in discord_ids if d):
        if notify_user(did, content):
            sent += 1
    return sent


def notify_captains(team_ids, content: str) -> int:
    """DM each given team's captain. Returns how many were sent. Never raises."""
    if not settings.discord_bot_token:
        return 0
    from . import db
    sent = 0
    for tid in team_ids:
        if not tid:
            continue
        try:
            cap = db.query_one(
                "SELECT discord_id FROM lan_players "
                "WHERE team_id=%s AND is_captain=1 AND discord_id IS NOT NULL LIMIT 1",
                (tid,),
            )
        except Exception:
            continue  # best-effort; never let a DM failure surface to the admin
        if cap and cap["discord_id"] and notify_user(cap["discord_id"], content):
            sent += 1
    return sent
