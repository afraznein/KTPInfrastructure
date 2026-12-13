"""?src= on links the site posts to Discord: added on the way out, and taken off
again on arrival so a copied address carries no tag."""
import pytest

from app import source_tags


def test_a_link_is_tagged_and_keeps_its_own_query():
    assert source_tags.tagged("https://e/teams", "discord") == "https://e/teams?src=discord"
    assert source_tags.tagged("https://e/a?edition=x&src=old", "discord") == "https://e/a?edition=x&src=discord"


def test_a_tagged_visit_is_sent_to_the_same_page_without_the_tag(client):
    r = client.get("/teams?src=discord", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/teams"
    assert r.headers["cache-control"] == "no-store"


def test_other_query_parameters_survive_the_redirect(client):
    r = client.get("/admin/registration?show=pending&src=discord&q=a%20b", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/admin/registration?show=pending&q=a+b"


def test_an_untagged_request_and_a_post_are_left_alone():
    assert source_tags.untagged_location("/teams", "") is None
    assert source_tags.untagged_location("/teams", "source=x") is None
    assert source_tags.untagged_location("/teams", "xsrc=1") is None


def test_a_tagged_post_is_not_redirected(client):
    r = client.post("/register?src=discord", follow_redirects=False)
    assert r.status_code != 302


def _raw_location(middleware_cls, path, query):
    """Drive the middleware with the raw path uvicorn passes; a test client would read '//x' as a host."""
    import asyncio
    sent = []

    async def inner(scope, receive, send):
        sent.append({"type": "http.response.start", "status": 200, "headers": []})

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b""}

    scope = {"type": "http", "method": "GET", "path": path, "query_string": query.encode()}
    asyncio.run(middleware_cls(inner)(scope, receive, send))
    start = sent[0]
    headers = dict(start["headers"])
    return start["status"], headers.get(b"location", b"").decode()


@pytest.mark.parametrize("path", ["//evil.example/x", "///evil.example/x", "//evil.example"])
def test_a_double_slash_path_stays_on_this_site(path):
    status, location = _raw_location(source_tags.SourceTagRedirectMiddleware, path, "src=discord")
    assert status == 302
    assert location.startswith("/") and not location.startswith("//"), location
