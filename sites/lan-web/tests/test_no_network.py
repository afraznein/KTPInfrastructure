"""The suite never reaches the network: the app swallows most send failures, so an
unstubbed Discord or HUD call would otherwise pass silently, or hang on a slow host."""
import urllib.request

import httpx
import pytest

from app import notify
from app.routes import public


def test_urlopen_is_refused_and_recorded(no_real_network):
    with pytest.raises(OSError):
        urllib.request.urlopen("https://discord.com/api/v10/users/@me")
    assert no_real_network == ["https://discord.com/api/v10/users/@me"]
    no_real_network.clear()


def test_httpx_is_refused_and_recorded(no_real_network):
    with pytest.raises(OSError):
        httpx.get("https://steamcommunity.com/openid/login")
    assert no_real_network == ["https://steamcommunity.com/openid/login"]
    no_real_network.clear()


def test_an_unstubbed_hud_read_is_caught_even_though_the_app_swallows_it(no_real_network):
    assert public._fetch_hud_servers() == {}
    assert no_real_network == [public.HUD_SERVERS_URL]
    no_real_network.clear()


def test_an_unstubbed_discord_post_is_caught_even_though_the_app_swallows_it(no_real_network, monkeypatch):
    monkeypatch.setattr(notify, "settings", type("S", (), {"discord_webhook_url": "https://discord.com/api/webhooks/1/x",
                                                          "discord_announce_role_id": ""})())
    monkeypatch.setattr(notify, "_record_post_failure", lambda *a: None)
    assert notify.post_announcement("hello") is False
    assert no_real_network == ["https://discord.com/api/webhooks/1/x"]
    no_real_network.clear()


def test_the_test_client_is_not_the_network(client, no_real_network):
    client.get("/")
    assert no_real_network == []
