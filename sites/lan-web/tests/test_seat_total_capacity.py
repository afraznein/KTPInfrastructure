"""How many matches run at once follows the seat total staff set in the terms:
every player sits at a PC, so fewer seats means fewer matches side by side.
With no seat total set, the venue default stands."""
import pytest

from app import stations, terms
from app.config import edition
from test_edition_readers import record  # noqa: F401  (fixture)


def seats(fake_db, n):
    fake_db.add("SELECT s.k, s.v FROM lan_settings s", [{"k": terms.key(edition(), "seats"), "v": str(n)}])


def test_with_no_seat_total_the_venue_default_stands(record):
    assert stations.venue_pcs() == stations.VENUE_PCS
    assert stations.capacity() == stations.match_capacity(stations.VENUE_PCS)


@pytest.mark.parametrize("n,cap", [(60, 5), (12, 1), (240, 20)])
def test_the_staff_seat_total_sets_matches_at_once(record, fake_db, n, cap):
    seats(fake_db, n)
    assert stations.venue_pcs() == n
    assert stations.capacity() == cap


def test_servers_still_cap_it_below_the_seats(record, fake_db):
    seats(fake_db, 240)
    record["server_count"] = 6
    assert stations.capacity() == 6


def test_fewer_seats_than_servers_caps_it_at_the_seats(record, fake_db):
    seats(fake_db, 36)
    record["server_count"] = 9
    assert stations.capacity() == 3


def test_an_unreadable_terms_table_falls_back_to_the_default(record, fake_db):
    def boom(_p):
        raise RuntimeError("down")
    fake_db.add("SELECT s.k, s.v FROM lan_settings s", boom)
    assert stations.venue_pcs() == stations.VENUE_PCS
