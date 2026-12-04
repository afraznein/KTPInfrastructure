"""Steam OpenID 2.0 sign-in: proof that the signed-in visitor owns a SteamID.

No API key is involved. Steam redirects the browser back with a signed
assertion, and this module pins that assertion to the flow that asked for it,
has Steam confirm the signature, and spends its nonce. The steps follow
keep-the-prac's verifySteamOpenIdAssertion."""
from __future__ import annotations

import datetime
import logging
import re
import time
from typing import NamedTuple
from urllib.parse import urlencode

import httpx

from . import db
from .registration import SteamId, normalize_steam_id

log = logging.getLogger(__name__)

ENDPOINT = "https://steamcommunity.com/openid/login"
NS = "http://specs.openid.net/auth/2.0"
_SELECT = NS + "/identifier_select"
_CLAIMED = re.compile(r"^https://steamcommunity\.com/openid/id/(\d{17})$", re.ASCII)
# Any of these left unsigned could be swapped in transit.
REQUIRED_SIGNED = ("op_endpoint", "return_to", "response_nonce", "assoc_handle",
                   "claimed_id", "identity")

NONCE_MAX_AGE = 300
NONCE_MAX_SKEW = 60
# A spent nonce stays on record a little past its window, for clock drift.
NONCE_RECORD_MARGIN = 60
NONCE_MAX_LEN = 255
_NONCE_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z", re.ASCII)
TIMEOUT = 10.0

# Session keys. The flow is what start() asked for; the proof is what a verified
# callback left for the registration form to read.
FLOW = "steam_flow"
PROOF = "steam_proof"
PROOF_TTL = 30 * 60


class Result(NamedTuple):
    valid: bool
    steam_id64: str | None = None
    reason: str | None = None


def login_url(return_to: str, realm: str) -> str:
    return ENDPOINT + "?" + urlencode({
        "openid.ns": NS, "openid.mode": "checkid_setup",
        "openid.return_to": return_to, "openid.realm": realm,
        "openid.identity": _SELECT, "openid.claimed_id": _SELECT})


def single_fields(pairs) -> dict[str, str] | None:
    """Every openid.* field, or None when one is repeated. A repeated key lets
    one reader take the first value and another the last, so what is checked
    here need not be what Steam is asked to confirm."""
    fields: dict[str, str] = {}
    for key, value in pairs:
        if not key.startswith("openid."):
            continue
        if key in fields:
            return None
        fields[key] = value
    return fields


def _nonce_issued(nonce: str) -> float | None:
    m = _NONCE_TIME.match(nonce or "")
    if not m:
        return None
    try:
        t = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return t.replace(tzinfo=datetime.timezone.utc).timestamp()


def check_locally(pairs, expected_return_to: str, now: float):
    """The checks that need no round trip: (fields, steam_id64, nonce) or a
    refusal reason. check_authentication only says Steam signed the assertion,
    not that it signed it for this flow on this site."""
    fields = single_fields(pairs)
    if fields is None:
        return "duplicate_param"

    def field(name):
        return fields.get("openid." + name)

    if field("mode") != "id_res":
        return "mode"
    if field("ns") != NS:
        return "ns"
    if field("op_endpoint") != ENDPOINT:
        return "op_endpoint"
    if not expected_return_to or field("return_to") != expected_return_to:
        return "return_to"
    signed = set((field("signed") or "").split(","))
    if any(name not in signed or field(name) is None for name in REQUIRED_SIGNED):
        return "unsigned_field"
    claimed = field("claimed_id") or ""
    m = _CLAIMED.match(claimed)
    if not m or field("identity") != claimed or not normalize_steam_id(m.group(1)).ok:
        return "identity"
    nonce = field("response_nonce") or ""
    issued = _nonce_issued(nonce)
    if (issued is None or len(nonce) > NONCE_MAX_LEN
            or issued > now + NONCE_MAX_SKEW or now - issued > NONCE_MAX_AGE):
        return "response_nonce"
    return fields, m.group(1), nonce


def ask_steam(fields: dict[str, str]) -> bool:
    """check_authentication: Steam's own word on whether it signed these fields."""
    body = dict(fields)
    body["openid.mode"] = "check_authentication"
    r = httpx.post(ENDPOINT, data=body, timeout=TIMEOUT, follow_redirects=False)
    if r.status_code != 200:
        return False
    return any(line.strip() == "is_valid:true" for line in r.text.split("\n"))


def _utc(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def consume_nonce(nonce: str, forget_after: float, now: float) -> str:
    """'first_use', 'replayed' or 'store_error'. The primary key is the single-use
    rule, so two callbacks racing on one nonce cannot both win."""
    try:
        db.execute_all([
            ("DELETE FROM lan_steam_openid_nonces WHERE forget_after < %s", (_utc(now),)),
            ("INSERT INTO lan_steam_openid_nonces (nonce, forget_after) VALUES (%s, %s)",
             (nonce, _utc(forget_after))),
        ])
    except db.IntegrityError:
        return "replayed"
    except Exception as e:
        log.error("steam nonce store failed: %s", type(e).__name__)
        return "store_error"
    return "first_use"


def verify(pairs, expected_return_to: str, *, now: float | None = None,
           ask=None, consume=None) -> Result:
    """Local pinning, then Steam's confirmation, then the nonce is spent.
    Spending it last keeps a refused assertion from burning it."""
    now = time.time() if now is None else now
    local = check_locally(pairs, expected_return_to, now)
    if isinstance(local, str):
        return Result(False, reason=local)
    fields, steam_id64, nonce = local
    try:
        confirmed = (ask or ask_steam)(fields)
    except Exception as e:
        log.warning("steam check_authentication failed: %s", type(e).__name__)
        confirmed = False
    if not confirmed:
        return Result(False, reason="check_authentication")
    expires = _nonce_issued(nonce) + NONCE_MAX_AGE + NONCE_RECORD_MARGIN
    use = (consume or consume_nonce)(nonce, expires, now)
    if use == "replayed":
        return Result(False, reason="nonce_replayed")
    if use != "first_use":
        return Result(False, reason="nonce_store")
    return Result(True, steam_id64)


# ── the proof a verified sign-in leaves in the session ───────────────────
def remember(request, discord_id: int, steam_id64: str) -> None:
    request.session[PROOF] = {"id64": steam_id64, "did": int(discord_id), "at": int(time.time())}


def proven(request, discord_id) -> SteamId | None:
    """The SteamID this Discord account proved in this session, while it is
    fresh. Bound to the Discord id so a second account signing in on the same
    browser does not inherit the first one's proof."""
    p = request.session.get(PROOF)
    if not isinstance(p, dict) or discord_id is None:
        return None
    try:
        fresh = 0 <= time.time() - int(p["at"]) <= PROOF_TTL
        if int(p["did"]) != int(discord_id) or not fresh:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    r = normalize_steam_id(p.get("id64"))
    return r if r.ok else None


def forget(request) -> None:
    request.session.pop(PROOF, None)
