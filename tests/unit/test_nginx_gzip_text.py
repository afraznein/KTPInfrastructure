"""The data server's gzip drop-in reaches every site on the box, FastDL included.

The GoldSrc client fetches maps, models, sounds and .txt/.res files from FastDL, so
only browser text types may be listed, and the drop-in must not switch gzip on by
itself (nginx.conf does that) or set anything a FastDL location already sets.
"""
import pathlib
import re

CONF = (pathlib.Path(__file__).resolve().parents[2]
        / "ops" / "data-server" / "nginx" / "conf.d" / "ktp-gzip-text.conf")
ALLOWED = {"text/css", "text/javascript", "application/javascript"}


def directives():
    body = [l.split("#", 1)[0].strip() for l in CONF.read_text(encoding="utf-8").splitlines()]
    return [l for l in body if l]


def test_it_is_named_for_the_conf_d_include():
    assert CONF.suffix == ".conf"


def test_only_browser_text_types_are_compressed():
    types = [d for d in directives() if d.startswith("gzip_types ")]
    assert len(types) == 1
    listed = set(re.findall(r"\S+", types[0].rstrip(";"))[1:])
    assert listed and listed <= ALLOWED, listed - ALLOWED


def test_nothing_else_is_changed():
    names = {d.split()[0] for d in directives()}
    assert names == {"gzip_types", "gzip_vary"}


def test_it_is_lf_only():
    assert b"\r" not in CONF.read_bytes()
