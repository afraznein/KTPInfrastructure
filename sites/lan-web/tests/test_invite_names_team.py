"""An invite link names the team before anyone signs in, approved or not."""
import re

from test_team_registration import CAPTAIN, cfg, post, register, sdb, sign_in  # noqa: F401


def test_a_signed_out_visitor_reads_which_team_invited_them(client, sdb, cfg):  # noqa: F811
    sign_in(client, CAPTAIN, "cap")
    register(client, name="Echo")
    post(client, "/register/invite", label="rifle")
    html = client.get("/register").text
    path = re.search(r"/invite/[\w-]{16,}", html).group(0)
    client.cookies.clear()
    page = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", client.get(path).text))
    assert "Echo invited you to its " in page and "Sign in to accept" in page
