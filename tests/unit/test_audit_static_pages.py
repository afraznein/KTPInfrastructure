"""scripts/audit-static-pages.py: tracked static pages against what their URLs serve.

No network: every case swaps the fetcher for a stub. The coverage cases keep the
page map honest, so a new page under sites/ is either compared or explained.
"""
from __future__ import annotations

import importlib.util
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "audit-static-pages.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("audit_static_pages_undertest", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _tracked(rel):
    return (ROOT / rel).read_bytes()


def _serve_tracked(url, timeout, *, mod):
    rel = next(k for k, v in mod.PAGES.items() if v == url)
    return _tracked(rel)


def test_every_static_page_is_classified(mod):
    pages = sorted(str(p.relative_to(ROOT)).replace("\\", "/")
                   for p in (ROOT / "sites").rglob("*.html")
                   if "lan-web" not in p.relative_to(ROOT / "sites").parts)
    assert pages, "found no HTML under sites/ -- the glob is blind"
    classified = set(mod.PAGES) | set(mod.NOT_SERVED_AS_TRACKED)
    assert [p for p in pages if p not in classified] == []


def test_no_classification_outlives_its_page(mod):
    for rel in list(mod.PAGES) + list(mod.NOT_SERVED_AS_TRACKED):
        assert (ROOT / rel).is_file(), rel


def test_every_compared_page_has_its_serving_path_recorded(mod):
    readme = (ROOT / "sites" / "README.md").read_text(encoding="utf-8")
    for rel, url in mod.PAGES.items():
        assert "`%s`" % rel in readme, rel
        assert url in readme, url


def test_all_matching_is_clean(mod):
    lines, drifted, blind = mod.check(mod.PAGES, 1,
                                      fetcher=lambda u, t: _serve_tracked(u, t, mod=mod))
    assert (drifted, blind) == (0, 0)
    assert all(line.startswith("MATCH") for line in lines)


def test_a_changed_page_is_a_finding(mod):
    def fetcher(url, timeout):
        body = _serve_tracked(url, timeout, mod=mod)
        return body + b"<!-- hand edit on the box -->" if url.endswith("/netcode/") else body
    lines, drifted, blind = mod.check(mod.PAGES, 1, fetcher=fetcher)
    assert (drifted, blind) == (1, 0)
    assert any(line.startswith("DRIFT") and "netcode" in line for line in lines)


def test_an_unreachable_page_is_could_not_look_and_drift_still_prints(mod):
    def fetcher(url, timeout):
        if url.endswith("/netcode/"):
            raise urllib.error.URLError("timed out")
        return b"not the tracked page"
    lines, drifted, blind = mod.check(mod.PAGES, 1, fetcher=fetcher)
    assert (drifted, blind) == (1, 1)
    assert any(line.startswith("DRIFT") for line in lines)


@pytest.mark.parametrize("case,expected", [("match", 0), ("drift", 1), ("down", 2)])
def test_exit_codes_follow_the_fleet_standard(mod, monkeypatch, capsys, case, expected):
    def fetcher(url, timeout):
        if case == "down":
            raise urllib.error.URLError("refused")
        body = _serve_tracked(url, timeout, mod=mod)
        return body if case == "match" else body + b" "
    monkeypatch.setattr(mod, "fetch", fetcher)
    assert mod.main([]) == expected
    out = capsys.readouterr().out
    assert "pages reached: %d/%d" % (0 if case == "down" else len(mod.PAGES),
                                      len(mod.PAGES)) in out


def test_report_file_is_written_on_request(mod, monkeypatch, tmp_path):
    fetcher = lambda u, t: _serve_tracked(u, t, mod=mod)  # noqa: E731
    monkeypatch.setattr(mod, "fetch", fetcher)
    out = tmp_path / "pages.txt"
    assert mod.main(["--out", str(out)]) == 0
    assert out.read_bytes().count(b"\r") == 0
    assert b"pages reached: 2/2" in out.read_bytes()
