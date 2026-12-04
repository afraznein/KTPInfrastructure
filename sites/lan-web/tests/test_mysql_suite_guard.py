"""The MySQL suite empties the roster tables of whatever database LAN_DB_*
names, so it refuses anything not named as a throwaway, and production."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests_mysql"))
from mysql_helpers import unsafe_database  # noqa: E402


@pytest.mark.parametrize("name,env", [("ktp_lan", "dev"), ("ktp_lan_test", "prod"),
                                      ("ktp_lan_test", "PROD"), ("test_ktp_lan", "dev"), ("", "dev")])
def test_a_database_that_may_be_real_is_refused(name, env):
    assert unsafe_database(name, env)


def test_a_throwaway_database_outside_production_is_allowed():
    assert unsafe_database("ktp_lan_test", "dev") == ""


def test_ci_names_its_database_as_a_throwaway():
    wf = (Path(__file__).resolve().parents[3] / ".github" / "workflows" / "lan-web-tests.yml").read_text(
        encoding="utf-8")
    assert "LAN_DB_NAME: ktp_lan_test" in wf and "MYSQL_DATABASE: ktp_lan_test" in wf
