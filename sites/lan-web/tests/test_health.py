"""/health touches the database and names the schema it found."""
from app import db


def test_health_names_the_newest_applied_migration(client, fake_db):
    fake_db.add("MAX(filename) AS newest FROM lan_schema_migrations",
                {"newest": "0026_rules_acceptance.sql"})
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok", "migration": "0026_rules_acceptance.sql"}


def test_health_is_not_green_when_the_database_is_down(client, monkeypatch):
    def down(*a, **k):
        raise ConnectionError("Can't connect to MySQL server on '127.0.0.1'")
    monkeypatch.setattr(db, "query_one", down)
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "db": "unreachable"}
    assert "127.0.0.1" not in r.text
