"""Uploads file into the running edition only, a past edition's pages offer no
upload form, and a stored photo is named for what it is, not what it was called."""
import io

import pytest

from app import config, site_gate
from conftest import sign_in
from test_gallery_upload_rules import IDENT, JSON, PLAYER, _roster, photo_dir  # noqa: F401  (fixture)
from test_upload_json import DEM, demo_dir  # noqa: F401  (fixture)
from test_upload_json import IDENT as DEMO_IDENT, DID

Image = pytest.importorskip("PIL.Image")
PAST = "philly-2025"


def _image(fmt) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (12, 80, 140)).save(buf, fmt)
    return buf.getvalue()


def _stored(photo_dir):
    return [p for p in photo_dir.iterdir() if "-thumb" not in p.name and p.suffix != ".part"]


# ── the stored name follows the detected format ──────────────────────────
def test_a_jpeg_uploaded_as_png_is_stored_and_served_as_jpeg(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("shot.png", _image("JPEG"))}, headers=JSON)
    assert r.json()["ok"]
    [stored] = _stored(photo_dir)
    assert stored.name == "000001.jpg"
    with Image.open(stored) as im:
        assert im.format == "JPEG"
    fake_db.add("SELECT stored_name FROM lan_photos WHERE id", {"stored_name": stored.name})
    served = client.get("/gallery/1/img")
    assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg"


def test_a_png_uploaded_as_jpg_is_stored_as_png(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    assert client.post("/gallery/upload", files={"file": ("shot.jpg", _image("PNG"))},
                       headers=JSON).json()["ok"]
    assert [p.name for p in _stored(photo_dir)] == ["000001.png"]


def test_a_correctly_named_jpeg_keeps_its_extension(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    assert client.post("/gallery/upload", files={"file": ("shot.jpeg", _image("JPEG"))},
                       headers=JSON).json()["ok"]
    assert [p.name for p in _stored(photo_dir)] == ["000001.jpg"]


# ── uploads refuse any edition but the running one ───────────────────────
def test_a_photo_naming_a_past_edition_is_refused_and_nothing_is_stored(client, fake_db, photo_dir):
    assert PAST != config.edition()
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("shot.png", _image("PNG"))},
                    data={"edition": PAST}, headers=JSON)
    assert r.status_code == 409
    assert not any(w[0].startswith("INSERT INTO lan_photos") for w in fake_db.writes)
    assert _stored(photo_dir) == []


def test_a_photo_naming_the_running_edition_is_filed(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("shot.png", _image("PNG"))},
                    data={"edition": config.edition()}, headers=JSON)
    assert r.json()["ok"]


def test_a_photo_naming_no_edition_key_at_all_is_a_bad_request(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("shot.png", _image("PNG"))},
                    data={"edition": "../../etc"}, headers=JSON)
    assert r.status_code == 400


def test_a_demo_naming_a_past_edition_is_refused(client, fake_db, demo_dir):
    fake_db.add("FROM lan_players p", DEMO_IDENT)
    sign_in(client, DID)
    r = client.post("/demos/upload", files={"file": ("m.dem", DEM)},
                    data={"edition": PAST}, headers=JSON)
    assert r.status_code == 409
    assert not any(w[0].startswith("INSERT INTO lan_demos") for w in fake_db.writes)
    assert list(demo_dir.iterdir()) == []
    ok = client.post("/demos/upload", files={"file": ("m.dem", DEM)},
                     data={"edition": config.edition()}, headers=JSON)
    assert ok.json()["ok"]


def test_the_lan_web_upload_forms_name_the_running_edition():
    from pathlib import Path
    tpl = Path(__file__).resolve().parents[1] / "app" / "templates"
    for name in ("gallery.html", "demos.html"):
        assert '<input type="hidden" name="edition" value="{{ edition_key() }}">' in \
            (tpl / name).read_text(encoding="utf-8")


# ── a past edition's page is served without its upload forms ─────────────
FORMS = ('<!--upload-forms-->\n<h3>Add to the record</h3>\n'
         '<form id="photo-form" hidden><input name="file"></form>\n'
         '<form id="demo-form" hidden><input name="file"></form>\n<!--/upload-forms-->\n')


def _page(ed, forms=FORMS):
    return (f'<!doctype html><html><body data-stats="on" data-edition="{ed}">\n'
            f'<div id="photogrid"></div>\n{forms}<p id="after">kept</p></body></html>')


def test_a_past_editions_page_loses_its_upload_block():
    out = site_gate.drop_past_uploads(_page(PAST))
    assert "photo-form" not in out and "demo-form" not in out and "Add to the record" not in out
    assert 'id="photogrid"' in out and 'id="after"' in out


def test_an_unmarked_older_build_still_loses_the_two_forms():
    unmarked = FORMS.replace("<!--upload-forms-->\n", "").replace("<!--/upload-forms-->\n", "")
    out = site_gate.drop_past_uploads(_page(PAST, unmarked))
    assert "photo-form" not in out and "demo-form" not in out and 'id="after"' in out


def test_the_running_editions_page_keeps_its_forms():
    page = _page(config.edition())
    assert site_gate.drop_past_uploads(page) == page


def test_page_bytes_serves_the_archive_without_forms(tmp_path):
    p = tmp_path / "index.html"
    p.write_text(_page(PAST), encoding="utf-8")
    body = site_gate.page_bytes(p, gated=False).decode("utf-8")
    assert "photo-form" not in body and 'id="photogrid"' in body
