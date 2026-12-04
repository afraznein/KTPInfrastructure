"""Tests against a real MySQL that migrate.py has built from empty.

The tests/ suite answers SQL with fakes, so the keys, foreign keys, generated
columns and INSERT ... SELECT guards registration depends on are only ever
exercised here. Run only when LAN_WEB_MYSQL_TESTS=1 and LAN_DB_* point at a
throwaway database: every test empties the tables it uses. The name must end
in _test and LAN_WEB_ENV must not be prod, or nothing runs."""
import os
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import app.main  # noqa: E402,F401  -- every route module loaded before settings are replaced

if os.environ.get("LAN_WEB_MYSQL_TESTS") != "1":
    collect_ignore_glob = ["test_*.py"]

from mysql_helpers import EDITION, STAFF, unsafe_database  # noqa: E402

if os.environ.get("LAN_WEB_MYSQL_TESTS") == "1":
    from app.config import settings as _settings
    _why = unsafe_database(_settings.db_name, _settings.env)
    if _why:
        pytest.exit(f"Refusing to run the MySQL tests: {_why}. They delete every team, player "
                    "and staff-log row in the database LAN_DB_* names.", returncode=2)

# Children before parents, so the deletes never trip a foreign key.
TABLES = ["lan_player_aliases", "lan_admin_audit", "lan_players", "lan_invites", "lan_teams",
          "lan_steam_openid_nonces"]


@pytest.fixture(autouse=True)
def clean():
    from app import db
    with db.get_conn() as conn, conn.cursor() as cur:
        for t in TABLES:
            cur.execute(f"DELETE FROM {t}")
    yield


@pytest.fixture(autouse=True)
def edition(monkeypatch):
    """Every loaded app module reads one replaced settings value."""
    from app import config
    s = replace(config.settings, edition=EDITION, registration_enabled=True,
                registration_closes="", roster_max=10, team_cap=None, entry_fee="",
                admin_discord_ids=frozenset({STAFF}))
    original = config.settings
    for name, mod in list(sys.modules.items()):
        if (name == "app" or name.startswith("app.")) and getattr(mod, "settings", None) is original:
            monkeypatch.setattr(mod, "settings", s)
    return s


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


@pytest.fixture
def staff_request():
    return SimpleNamespace(session={"discord_id": STAFF, "discord_name": "staff"})
