"""Gallery originals are public, so they are kept without the EXIF a phone writes
into them (where the photo was taken among it), turned upright first so the
orientation tag can go too. Photos stored before this are fixed by a re-runnable
tool that only reports unless told to write."""
import io
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app import config, photos
from conftest import sign_in
from test_gallery_upload_rules import IDENT, JSON, PLAYER, _roster, photo_dir  # noqa: F401  (fixture)

Image = pytest.importorskip("PIL.Image")
GPS_IFD = 0x8825
ORIENTATION = 0x0112


def _exif(orientation):
    ex = Image.Exif()
    ex[ORIENTATION] = orientation
    ex[0x010F] = "PhoneMaker"
    ex[GPS_IFD] = {1: "N", 2: (40.0, 1.0, 2.0), 3: "W", 4: (75.0, 3.0, 4.0)}
    return ex


def _photo(fmt, orientation=6, size=(40, 20), **kw) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 10, 10)).save(buf, fmt, exif=_exif(orientation), **kw)
    return buf.getvalue()


def _read(path):
    with Image.open(path) as im:
        return dict(im.getexif()), im.getexif().get_ifd(GPS_IFD), im.size, dict(im.info)


@pytest.mark.parametrize("fmt,ext", [("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp")])
def test_exif_and_gps_are_gone_and_the_photo_is_upright(tmp_path, fmt, ext):
    p = tmp_path / f"a.{ext}"
    p.write_bytes(_photo(fmt, orientation=6))
    before, gps, size, _ = _read(p)
    assert gps and before[ORIENTATION] == 6 and size == (40, 20)      # control: the fixture carries them
    assert photos.strip_metadata(p) is True
    after, gps, size, info = _read(p)
    assert after == {} and gps == {} and "exif" not in info
    assert size == (20, 40)                                           # rotated, as a viewer would show it
    assert photos.strip_metadata(p) is False                          # nothing left to strip


def test_an_upright_jpeg_keeps_its_pixels_and_loses_its_comment(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(_photo("JPEG", orientation=1, comment=b"home address"))
    with Image.open(p) as im:
        pixels = im.tobytes()
    assert photos.strip_metadata(p) is True
    after, _gps, size, info = _read(p)
    assert after == {} and "comment" not in info and size == (40, 20)
    with Image.open(p) as im:
        assert im.tobytes() == pixels


def test_a_clean_file_and_a_gif_are_left_byte_for_byte(tmp_path):
    clean, gif = tmp_path / "c.jpg", tmp_path / "g.gif"
    Image.new("RGB", (10, 10)).save(clean, "JPEG")
    Image.new("P", (10, 10)).save(gif, "GIF")
    want = clean.read_bytes(), gif.read_bytes()
    assert photos.strip_metadata(clean) is False and photos.strip_metadata(gif) is False
    assert (clean.read_bytes(), gif.read_bytes()) == want
    assert not list(tmp_path.glob("*.strip"))


def test_an_upload_is_stored_without_its_exif(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("phone.jpg", _photo("JPEG"))}, headers=JSON)
    assert r.json()["ok"]
    [stored] = [p for p in photo_dir.iterdir() if p.suffix == ".jpg" and "-thumb" not in p.name]
    exif, gps, size, _ = _read(stored)
    assert exif == {} and gps == {} and size == (20, 40)


def test_an_image_that_cannot_be_rewritten_is_refused_not_published(client, fake_db, photo_dir, monkeypatch):
    def boom(_p):
        raise OSError("cannot write")
    monkeypatch.setattr(photos, "strip_metadata", boom)
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("phone.jpg", _photo("JPEG"))}, headers=JSON)
    assert r.status_code == 400
    assert not any(w[0].startswith("INSERT INTO lan_photos") for w in fake_db.writes)
    assert list(photo_dir.iterdir()) == []


@pytest.fixture
def backfill(tmp_path, fake_db, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import strip_photo_exif
    monkeypatch.setattr(photos, "settings", replace(config.settings, photo_dir=str(tmp_path)))
    (tmp_path / "000001.jpg").write_bytes(_photo("JPEG"))
    Image.new("RGB", (10, 10)).save(tmp_path / "000002.jpg", "JPEG")
    fake_db.add("SELECT id, stored_name FROM lan_photos", [
        {"id": 1, "stored_name": "000001.jpg"}, {"id": 2, "stored_name": "000002.jpg"},
        {"id": 3, "stored_name": "pending"}])
    return strip_photo_exif, tmp_path


def test_the_backfill_only_reports_without_apply(backfill, capsys):
    tool, d = backfill
    want = (d / "000001.jpg").read_bytes()
    assert tool.main([]) == 0
    out = capsys.readouterr().out
    assert "would strip 1, already clean 1" in out and "dry run" in out
    assert (d / "000001.jpg").read_bytes() == want


def test_the_backfill_strips_with_apply_and_is_rerunnable(backfill, capsys):
    tool, d = backfill
    assert tool.main(["--apply"]) == 0
    assert _read(d / "000001.jpg")[1] == {}
    assert tool.main(["--apply"]) == 0
    assert "stripped 0, already clean 2" in capsys.readouterr().out
