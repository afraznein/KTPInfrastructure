"""A test session must survive the wall clock stepping back between the moment a
cookie is minted and the request that carries it: the server refuses a cookie
whose signature age is below zero, which reads as a signed-out user."""
import base64
import json

import itsdangerous
import pytest

from app.config import settings

from conftest import sign_in

REMOVE = "/register/player/remove"


@pytest.fixture
def clock_behind(monkeypatch):
    """From here on the server's clock reads thirty seconds earlier."""
    real = itsdangerous.TimestampSigner.get_timestamp

    def step(back):
        monkeypatch.setattr(itsdangerous.TimestampSigner, "get_timestamp",
                            lambda self: real(self) - back)
    return step


@pytest.fixture
def rosterless(fake_db):
    # Signed in but on no roster: 403. Not signed in at all: 401.
    fake_db.add("FROM lan_players p JOIN lan_teams t", None)
    return fake_db


def test_a_cookie_signed_now_is_refused_after_the_clock_steps_back(client, rosterless, clock_behind):
    """The control: this is the failure the backdated test signer prevents."""
    data = base64.b64encode(json.dumps({"discord_id": 1, "discord_name": "a"}).encode())
    client.cookies.set("session", itsdangerous.TimestampSigner(settings.secret_key).sign(data).decode())
    assert client.post(REMOVE, data={"player_id": "1"}, follow_redirects=False).status_code == 403
    clock_behind(30)
    assert client.post(REMOVE, data={"player_id": "1"}, follow_redirects=False).status_code == 401


def test_sign_in_survives_the_clock_stepping_back(client, rosterless, clock_behind):
    sign_in(client, 1, "a")
    clock_behind(30)
    for _ in range(5):
        assert client.post(REMOVE, data={"player_id": "1"}, follow_redirects=False).status_code == 403
