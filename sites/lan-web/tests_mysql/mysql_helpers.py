"""Shared by the MySQL tests; kept out of conftest so nothing imports a conftest."""
import base64
import json

EDITION, OTHER_EDITION = "philly-2027", "philly-2026"
STAFF = 100000000000000901


def unsafe_database(db_name: str, env: str) -> str:
    """Why this suite must not run against that database, or "" if it may.
    Every test empties the roster tables, so only a database named as a
    throwaway qualifies, and never under a production environment."""
    if (env or "").strip().lower() == "prod":
        return "LAN_WEB_ENV is prod"
    if not (db_name or "").endswith("_test"):
        return f"database {db_name!r} does not end in _test"
    return ""


def sign_in(client, discord_id, name="player"):
    """The cookie SessionMiddleware writes after OAuth, minted directly."""
    import itsdangerous
    from app.config import settings
    client.cookies.clear()
    data = base64.b64encode(json.dumps({"discord_id": discord_id, "discord_name": name}).encode())
    client.cookies.set("session", itsdangerous.TimestampSigner(settings.secret_key).sign(data).decode())


def prove_steam(client, steam):
    """Leave the session as a verified Steam sign-in would. Call after sign_in."""
    import time

    import itsdangerous
    from app import registration, steam_openid
    from app.config import settings
    signer = itsdangerous.TimestampSigner(settings.secret_key)
    # The app re-issues the cookie under its own domain; that copy is the live one.
    held = sorted((c for c in client.cookies.jar if c.name == "session"),
                  key=lambda c: bool(c.domain))
    s = json.loads(base64.b64decode(signer.unsign(held[-1].value)))
    s[steam_openid.PROOF] = {"id64": registration.normalize_steam_id(steam).steam_id64,
                             "did": s["discord_id"], "at": int(time.time())}
    client.cookies.clear()
    client.cookies.set("session", signer.sign(base64.b64encode(json.dumps(s).encode())).decode())


def rows(sql, *params):
    from app import db
    return db.query_all(sql, params)


def one(sql, *params):
    from app import db
    return db.query_one(sql, params)


def make_team(name="Alpha", edition=EDITION):
    from app import db
    return db.execute("INSERT INTO lan_teams (edition, name, tag) VALUES (%s,%s,%s)",
                      (edition, name, name[:3].upper()))


def make_player(team_id, name, steam, discord_id, edition=EDITION):
    from app import db
    return db.execute(
        "INSERT INTO lan_players (edition, team_id, discord_id, steam_id, display_name) "
        "VALUES (%s,%s,%s,%s,%s)", (edition, team_id, discord_id, steam, name))
