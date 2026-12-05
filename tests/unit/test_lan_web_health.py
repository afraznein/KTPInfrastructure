"""The lan-web deploy's last step: a service that answers 500 or 503 is still
`active` and its files still match, so only /health can fail the deploy."""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ktp_lan_web_health", ROOT / "scripts" / "ktp-lan-web-health.py")
health = importlib.util.module_from_spec(spec)
sys.modules["ktp_lan_web_health"] = health
spec.loader.exec_module(health)

NEWEST = "0036_report_pooling.sql"


def reply(code, doc):
    body = doc if isinstance(doc, str) else json.dumps(doc)
    return f"{body}\n{code}\n"


def test_ok_on_the_newest_migration_passes():
    rc, _ = health.verdict(reply(200, {"status": "ok", "db": "ok", "migration": NEWEST}), NEWEST)
    assert rc == 0


def test_a_degraded_service_fails():
    rc, msg = health.verdict(reply(503, {"status": "degraded", "db": "unreachable"}), NEWEST)
    assert rc == 1 and "503" in msg


def test_a_500_fails_whatever_the_body():
    assert health.verdict(reply(500, "Internal Server Error"), NEWEST)[0] == 1


def test_no_answer_is_could_not_look_not_healthy():
    assert health.verdict("", NEWEST)[0] == 2
    assert health.verdict(reply("000", ""), NEWEST)[0] == 2


def test_a_200_that_is_not_ok_fails():
    assert health.verdict(reply(200, {"status": "starting"}), NEWEST)[0] == 1
    assert health.verdict(reply(200, "<html>"), NEWEST)[0] == 1


def test_a_schema_behind_the_checkout_fails_unless_allowed():
    old = reply(200, {"status": "ok", "migration": "0035_awards_published_per_edition.sql"})
    assert health.verdict(old, NEWEST)[0] == 1
    rc, msg = health.verdict(old, NEWEST, allow_behind=True)
    assert rc == 0 and "WARNING" in msg


def test_newest_reads_the_checkouts_migrations():
    names = sorted(p.name for p in (ROOT / "sites" / "lan-web" / "migrations").glob("*.sql"))
    assert health.newest_migration() == names[-1]


def test_the_deploy_exits_nonzero_on_an_unhealthy_service():
    text = (ROOT / "provision" / "deploy-lan-web.sh").read_text(encoding="utf-8")
    assert "scripts/ktp-lan-web-health.py" in text
    assert 'if [ "$HEALTH_RC" -ne 0 ]; then' in text and "exit 4" in text
    assert "/health\" || true" not in text
