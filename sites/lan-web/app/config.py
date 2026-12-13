"""Environment-backed settings for the LAN web service."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .parse import as_int
from .stations import VENUE_PCS


@dataclass(frozen=True)
class Settings:
    env: str
    secret_key: str
    base_url: str
    bind_host: str
    bind_port: int
    root_path: str
    discord_client_id: str
    discord_client_secret: str
    discord_redirect_uri: str
    discord_bot_token: str
    discord_webhook_url: str
    discord_announce_role_id: str
    discord_relay_url: str
    discord_relay_auth: str
    photo_report_channel_id: str
    photo_report_ping_user_id: str
    feedback_channel_id: str
    registration_alert_channel_id: str
    site_dir: str
    site_mount: str
    site_at_root: bool
    match_slugs_path: str
    owner_discord_id: str
    edition: str
    edition_name: str
    timezone: str
    registration_enabled: bool
    registration_closes: str
    roster_max: int
    roster_lock_at: str
    min_roster: int
    team_cap: int | None
    seats: int
    entry_fee: str
    league_history_url: str
    league_history_secret: str
    photo_thumb_px: int
    admin_discord_ids: frozenset
    master_admin_discord_ids: frozenset
    db_host: str
    db_port: int
    db_user: str
    db_password: str
    db_name: str
    demo_dir: str
    demo_max_bytes: int
    photo_dir: str
    photo_max_bytes: int
    payment_info: str = ""
    insights_file: str = "/var/lib/lan-web/insights/daily.jsonl"

    @property
    def is_prod(self) -> bool:
        return self.env.lower() == "prod"


def _parse_ids(raw: str) -> frozenset:
    # A bad id in here used to be a startup crash in the admin allowlist.
    ids = (as_int(x) for x in raw.replace(",", " ").split())
    return frozenset(n for n in ids if n is not None)


# Env-driven so a wrong id is a config change rather than a redeploy. An unset
# variable falls back rather than emptying: no masters means nobody can publish
# an award at all.
MASTER_ADMINS = "218890328273321984,143944554440163328,749415733393621101"

# Public in this repo, so it signs nothing in production.
DEV_SECRET_KEY = "dev-insecure-change-me"
MIN_SECRET_KEY_LEN = 32


# Retired key -> the key it became. Old links and old env files still carry these.
LEGACY_EDITIONS = {"denver-2027": "philly-2027"}


def canonical_edition(key: str) -> str:
    """The current key for an edition, so a retired one still finds its rows."""
    return LEGACY_EDITIONS.get(key, key)


def load() -> Settings:
    return Settings(
        env=os.getenv("LAN_WEB_ENV", "dev"),
        secret_key=os.getenv("LAN_WEB_SECRET_KEY", DEV_SECRET_KEY),
        base_url=os.getenv("LAN_WEB_BASE_URL", "http://127.0.0.1:8099"),
        bind_host=os.getenv("LAN_WEB_BIND_HOST", "127.0.0.1"),
        bind_port=int(os.getenv("LAN_WEB_BIND_PORT", "8099")),
        root_path=os.getenv("LAN_WEB_ROOT_PATH", ""),
        discord_client_id=os.getenv("DISCORD_CLIENT_ID", ""),
        discord_client_secret=os.getenv("DISCORD_CLIENT_SECRET", ""),
        discord_redirect_uri=os.getenv("DISCORD_REDIRECT_URI", ""),
        discord_bot_token=os.getenv("LAN_DISCORD_BOT_TOKEN", ""),
        discord_webhook_url=os.getenv("LAN_DISCORD_WEBHOOK_URL", ""),
        discord_announce_role_id=os.getenv("LAN_DISCORD_ANNOUNCE_ROLE_ID", "1343215543175352392"),
        # The relay URL already carries its /reply path — appending it again 404s.
        discord_relay_url=os.getenv("LAN_DISCORD_RELAY_URL", ""),
        discord_relay_auth=os.getenv("LAN_DISCORD_RELAY_AUTH", ""),
        photo_report_channel_id=os.getenv("LAN_PHOTO_REPORT_CHANNEL_ID", "1535106233877663744"),
        photo_report_ping_user_id=os.getenv("LAN_PHOTO_REPORT_PING_USER_ID", "218890328273321984"),
        feedback_channel_id=os.getenv("LAN_FEEDBACK_CHANNEL_ID", "1535106233877663744"),
        # Staff hear about new teams and free agents in the same channel as feedback.
        registration_alert_channel_id=os.getenv("LAN_REGISTRATION_ALERT_CHANNEL_ID",
                                                "1535106233877663744"),
        site_dir=os.getenv("LAN_SITE_DIR", ""),
        site_mount=os.getenv("LAN_SITE_MOUNT", "/2026"),
        # Serve the WSDoD site at "/" as well, and move the LAN briefing to
        # /lan. Off by default so deploying this is a no-op and the switch is
        # an env change plus a restart — which is also the rollback.
        site_at_root=os.getenv("LAN_SITE_AT_ROOT", "").lower() in ("1", "true", "yes"),
        # The build's frozen key → slug map, read at runtime. Defaults to the
        # repo layout; a standalone deploy sets the path. Absent is survivable —
        # the raw-key redirect 404s and every slug URL is unaffected.
        match_slugs_path=os.getenv(
            "LAN_MATCH_SLUGS",
            str(Path(__file__).resolve().parents[2] / "wsdod-lan-2026" /
                "lan-stats" / "match-slugs.json"),
        ),
        # Who the awards page offers its close button to. Any staff may close a vote.
        owner_discord_id=os.getenv("LAN_OWNER_DISCORD_ID", "218890328273321984"),
        # The edition registration reads and writes. Rosters are kept between
        # events, so the next one starts by changing this, not by clearing them.
        edition=canonical_edition((os.getenv("LAN_EDITION") or "").strip() or "philly-2026"),
        # What people read. Unset derives it from the key ("philly-2027" ->
        # "Philly 2027"), so a new edition needs no code change.
        edition_name=(os.getenv("LAN_EDITION_NAME") or "").strip(),
        # The venue's IANA zone, e.g. America/Denver. Unset keeps the fixed
        # UTC-4 "EDT" stamp the Philly events used.
        timezone=(os.getenv("LAN_TIMEZONE") or "").strip(),
        # Off unless set, so deploying this cannot open sign-ups on a past
        # edition: switching LAN_EDITION and this together is the opening act.
        registration_enabled=os.getenv("LAN_REGISTRATION", "").lower() in ("1", "true", "yes"),
        # ISO 8601 with an offset, e.g. 2027-06-30T23:59:00-06:00. Unset = open.
        registration_closes=(os.getenv("LAN_REGISTRATION_CLOSES") or "").strip(),
        roster_max=as_int(os.getenv("LAN_ROSTER_MAX"), 10) or 10,
        # ISO 8601 with an offset. The edition record's lock wins; with neither
        # set, rosters lock when the event starts.
        roster_lock_at=(os.getenv("LAN_ROSTER_LOCK_AT") or "").strip(),
        # Players a team needs before it is seeded or drawn; approval takes any size. 0 is off.
        min_roster=max(0, as_int(os.getenv("LAN_MIN_ROSTER"), 6)),
        team_cap=as_int(os.getenv("LAN_TEAM_CAP")) or None,
        # Every confirmed player takes a seat, subs included.
        seats=as_int(os.getenv("LAN_SEATS"), VENUE_PCS) or VENUE_PCS,
        entry_fee=(os.getenv("LAN_ENTRY_FEE") or "").strip(),
        payment_info=(os.getenv("LAN_PAYMENT_INFO") or "").strip(),
        # Written nightly by scripts/ktp-lan-traffic.py; the staff insights page reads it.
        insights_file=(os.getenv("LAN_INSIGHTS_FILE") or "").strip()
        or "/var/lib/lan-web/insights/daily.jsonl",
        # ktpleague.gg's internal history route and its shared secret. Either
        # unset leaves registration working and shows the league half as unavailable.
        league_history_url=(os.getenv("LAN_LEAGUE_HISTORY_URL") or "").strip(),
        league_history_secret=(os.getenv("LAN_LEAGUE_HISTORY_SECRET") or "").strip(),
        photo_thumb_px=int(os.getenv("LAN_PHOTO_THUMB_PX", "480")),
        admin_discord_ids=_parse_ids(os.getenv("LAN_ADMIN_DISCORD_IDS", "")),
        master_admin_discord_ids=_parse_ids(
            os.getenv("LAN_MASTER_ADMIN_DISCORD_IDS", "") or MASTER_ADMINS),
        db_host=os.getenv("LAN_DB_HOST", "127.0.0.1"),
        db_port=int(os.getenv("LAN_DB_PORT", "3306")),
        db_user=os.getenv("LAN_DB_USER", "ktp_lan"),
        db_password=os.getenv("LAN_DB_PASSWORD", ""),
        db_name=os.getenv("LAN_DB_NAME", "ktp_lan"),
        demo_dir=os.getenv(
            "LAN_DEMO_DIR",
            str(Path(__file__).resolve().parent.parent / "data" / "demos"),
        ),
        demo_max_bytes=int(os.getenv("LAN_DEMO_MAX_MB", "250")) * 1024 * 1024,
        photo_dir=os.getenv(
            "LAN_PHOTO_DIR",
            str(Path(__file__).resolve().parent.parent / "data" / "photos"),
        ),
        photo_max_bytes=int(os.getenv("LAN_PHOTO_MAX_MB", "15")) * 1024 * 1024,
    )


settings = load()


def secret_key_problem(s: Settings) -> str | None:
    """Why this session key must not sign production cookies, or None."""
    if not s.is_prod:
        return None
    key = (s.secret_key or "").strip()
    if key == DEV_SECRET_KEY:
        return "LAN_WEB_SECRET_KEY is unset or the public development default"
    if len(key) < MIN_SECRET_KEY_LEN:
        return f"LAN_WEB_SECRET_KEY is shorter than {MIN_SECRET_KEY_LEN} characters"
    return None


def edition() -> str:
    """The edition team and player reads scope to, looked up at call time."""
    return settings.edition


# An edition key as the site writes them: 'philly-2026', 'philly-2027'.
_EDITION_KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


def asked_edition(raw: str | None) -> str:
    """The edition a reader asked for, or the running one when none was named.
    ValueError for anything that is not an edition key."""
    raw = (raw or "").strip()
    if not raw:
        return edition()
    if not _EDITION_KEY.fullmatch(raw):
        raise ValueError("Not an edition.")
    return canonical_edition(raw)


def edition_label(key: str) -> str:
    """'philly-2027' -> 'Philly 2027', the form the static site's edition chips use."""
    return " ".join(p[:1].upper() + p[1:] for p in (key or "").replace("_", "-").split("-") if p)


def edition_name(s: Settings | None = None) -> str:
    """The human name of the running edition, looked up at call time: the
    edition record's, else LAN_EDITION_NAME, else derived from the key."""
    s = s or settings
    from . import terms
    return (terms.edition_record(s.edition).name or getattr(s, "edition_name", "")
            or edition_label(s.edition))
