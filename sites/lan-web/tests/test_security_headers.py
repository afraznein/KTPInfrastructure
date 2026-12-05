"""Production refuses the public session key; rendered pages carry a script
policy whose nonce matches their inline scripts; nothing is type-sniffed."""
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app import config
from test_confirm_no_script_injection import fake  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app" / "templates"
GOOD_KEY = "k" * config.MIN_SECRET_KEY_LEN


# ── the session key ──────────────────────────────────────────────────────
@pytest.mark.parametrize("key", [config.DEV_SECRET_KEY, "", "   ", "short-but-set"])
def test_production_refuses_a_public_or_short_key(key):
    s = replace(config.settings, env="prod", secret_key=key)
    assert config.secret_key_problem(s)


def test_production_accepts_a_long_random_key():
    assert config.secret_key_problem(replace(config.settings, env="prod", secret_key=GOOD_KEY)) is None


def test_development_keeps_working_on_the_default():
    s = replace(config.settings, env="dev", secret_key=config.DEV_SECRET_KEY)
    assert config.secret_key_problem(s) is None


def _import_main(**env):
    full = {k: v for k, v in os.environ.items() if not k.startswith("LAN_WEB_")}
    full.update(env)
    return subprocess.run([sys.executable, "-c", "import app.main"], cwd=ROOT, env=full,
                          capture_output=True, text=True)


def test_the_app_does_not_start_in_production_without_a_key():
    r = _import_main(LAN_WEB_ENV="prod")
    assert r.returncode != 0
    assert "refuses to start in production" in r.stderr


def test_the_app_starts_in_production_with_a_real_key():
    # control: the refusal above is the key, not some other import failure
    r = _import_main(LAN_WEB_ENV="prod", LAN_WEB_SECRET_KEY=GOOD_KEY)
    assert r.returncode == 0, r.stderr[-1500:]


# ── headers ──────────────────────────────────────────────────────────────
def _policy(r):
    return dict(p.strip().split(" ", 1) for p in r.headers["content-security-policy"].split(";"))


def test_a_rendered_page_carries_the_policy_and_its_nonce(client, fake):  # noqa: F811
    r = client.get("/watch")
    assert r.status_code == 200
    pol = _policy(r)
    assert "'unsafe-inline'" not in pol["script-src"]
    assert pol["frame-ancestors"] == "'none'" and r.headers["x-frame-options"] == "DENY"
    assert pol["object-src"] == "'none'" and pol["base-uri"] == "'none'"
    nonce = re.search(r"'nonce-([^']+)'", pol["script-src"]).group(1)
    inline = re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", r.text)
    assert inline and all(f'nonce="{nonce}"' in attrs for attrs in inline)


def test_each_request_gets_a_fresh_nonce(client, fake):  # noqa: F811
    a, b = (_policy(client.get("/watch"))["script-src"] for _ in range(2))
    assert a != b


def test_nosniff_is_on_every_response_including_static_files(client, fake):  # noqa: F811
    for path in ("/watch", "/static/confirm.js", "/health-nonexistent"):
        assert client.get(path).headers.get("x-content-type-options") == "nosniff", path


def test_the_policy_is_on_pages_not_on_static_files(client):
    assert "content-security-policy" not in client.get("/static/confirm.js").headers


# ── templates ────────────────────────────────────────────────────────────
_HANDLER = re.compile(r"""<[^>]*\son[a-z]+\s*=""", re.S)


def test_no_template_has_an_inline_handler():
    files = sorted(TEMPLATES.glob("*.html"))
    assert len(files) > 20                                   # control: the probe sees the templates
    assert _HANDLER.search('<button onclick="x()">')        # control: the probe matches one
    hits = [p.name for p in files if _HANDLER.search(p.read_text(encoding="utf-8"))]
    assert hits == []


def test_every_inline_script_carries_the_nonce():
    bare = []
    for p in sorted(TEMPLATES.glob("*.html")):
        for attrs in re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", p.read_text(encoding="utf-8")):
            if "csp_nonce(request)" not in attrs:
                bare.append(p.name)
    assert bare == []


@pytest.mark.parametrize("base", ["base.html", "reg_base.html"])
def test_both_page_shells_load_the_behaviour_script(base):
    assert "confirm.js" in (TEMPLATES / base).read_text(encoding="utf-8")


@pytest.mark.parametrize("base", ["base.html", "reg_base.html"])
def test_both_page_shells_use_the_shared_header(base):
    assert '{% include "_site_header.html" %}' in (TEMPLATES / base).read_text(encoding="utf-8")


@pytest.mark.parametrize("base", ["_site_header.html", "invite.html"])
def test_sign_out_is_a_post_form(base):
    src = (TEMPLATES / base).read_text(encoding="utf-8")
    assert re.search(r"""<form[^>]*method="post"[^>]*url_for\('logout'\)""", src)
    assert not re.search(r"""<a [^>]*href="\{\{ url_for\('logout'\)""", src)
