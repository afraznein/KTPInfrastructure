"""Shared by the MySQL tests; kept out of conftest so nothing imports a conftest."""
import base64
import json

EDITION, OTHER_EDITION = "denver-2027", "philly-2026"
STAFF = 100000000000000901


def sign_in(client, discord_id, name="player"):
    """The cookie SessionMiddleware writes after OAuth, minted directly."""
    import itsdangerous
    from app.config import settings
    client.cookies.clear()
    data = base64.b64encode(json.dumps({"discord_id": discord_id, "discord_name": name}).encode())
    client.cookies.set("session", itsdangerous.TimestampSigner(settings.secret_key).sign(data).decode())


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
