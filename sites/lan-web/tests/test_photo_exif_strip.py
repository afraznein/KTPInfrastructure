"""Gallery originals are public, so they are kept without the EXIF a phone writes
into them (where the photo was taken among it), turned upright first so the
orientation tag can go too. Photos stored before this are fixed by a re-runnable
tool that only reports unless told to write."""
import hashlib
import io
import os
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


def _mpo(orientation=6) -> bytes:
    """A phone-style MPO: a primary frame and an appended second frame, GPS in both."""
    buf = io.BytesIO()
    primary = Image.new("RGB", (40, 20), (200, 10, 10))
    second = Image.new("RGB", (20, 10), (10, 10, 200))
    primary.save(buf, "MPO", save_all=True, append_images=[second], exif=_exif(orientation))
    return buf.getvalue()


def _assert_plain_jpeg(path):
    data = path.read_bytes()
    with Image.open(path) as im:
        assert im.format == "JPEG" and getattr(im, "n_frames", 1) == 1
        exif = im.getexif()
        assert dict(exif) == {} and exif.get_ifd(GPS_IFD) == {}
        assert "mp" not in im.info and "exif" not in im.info
    assert b"Exif\x00\x00" not in data and b"MPF\x00" not in data


def test_the_mpo_fixture_carries_gps_in_every_frame(tmp_path):
    p = tmp_path / "m.jpg"
    p.write_bytes(_mpo())
    assert p.read_bytes().count(b"Exif\x00\x00") == 2
    with Image.open(p) as im:
        assert im.format == "MPO" and im.n_frames == 2
        for i in range(2):
            im.seek(i)
            assert im.getexif().get_ifd(GPS_IFD)


@pytest.mark.parametrize("orientation,size", [(6, (20, 40)), (1, (40, 20))])
def test_an_mpo_is_flattened_to_its_upright_primary_frame(tmp_path, orientation, size):
    p = tmp_path / "m.jpg"
    p.write_bytes(_mpo(orientation))
    assert photos.carries_metadata(p) is True
    assert photos.strip_metadata(p) is True
    _assert_plain_jpeg(p)
    with Image.open(p) as im:
        assert im.size == size
        r, g, b = im.convert("RGB").getpixel((5, 5))
        assert r > 150 and b < 60                                     # the primary frame, not the second
    assert photos.carries_metadata(p) is False and photos.strip_metadata(p) is False


def test_a_jpeg_with_gps_after_its_first_image_is_not_called_clean(tmp_path):
    p = tmp_path / "t.jpg"
    Image.new("RGB", (10, 10)).save(p, "JPEG")
    p.write_bytes(p.read_bytes() + _photo("JPEG"))
    with Image.open(p) as im:
        assert im.format == "JPEG" and dict(im.getexif()) == {}      # control: the primary looks clean
    assert photos.carries_metadata(p) is True
    assert photos.strip_metadata(p) is True
    _assert_plain_jpeg(p)


def test_an_mpo_upload_is_stored_as_a_plain_jpeg(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("phone.jpg", _mpo())}, headers=JSON)
    assert r.json()["ok"]
    [stored] = [p for p in photo_dir.iterdir() if p.suffix == ".jpg" and "-thumb" not in p.name]
    _assert_plain_jpeg(stored)
    with Image.open(stored) as im:
        assert im.size == (20, 40)


@pytest.fixture
def mpo_backfill(tmp_path, fake_db, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import strip_photo_exif
    monkeypatch.setattr(photos, "settings", replace(config.settings, photo_dir=str(tmp_path)))
    (tmp_path / "000001.jpg").write_bytes(_mpo())
    Image.new("RGB", (10, 10)).save(tmp_path / "000002.jpg", "JPEG")
    fake_db.add("SELECT id, stored_name FROM lan_photos", [
        {"id": 1, "stored_name": "000001.jpg"}, {"id": 2, "stored_name": "000002.jpg"}])
    return strip_photo_exif, tmp_path


def test_the_backfill_lists_an_mpo_and_leaves_it_in_a_dry_run(mpo_backfill, capsys):
    tool, d = mpo_backfill
    want = (d / "000001.jpg").read_bytes()
    assert tool.main([]) == 0
    out = capsys.readouterr().out
    assert "* " in out and "000001.jpg" in out and "would strip 1, already clean 1" in out
    assert (d / "000001.jpg").read_bytes() == want


def test_the_backfill_flattens_an_mpo_and_leaves_a_clean_jpeg_alone(mpo_backfill, capsys):
    tool, d = mpo_backfill
    clean = hashlib.md5((d / "000002.jpg").read_bytes()).hexdigest()
    assert tool.main(["--apply"]) == 0
    _assert_plain_jpeg(d / "000001.jpg")
    assert hashlib.md5((d / "000002.jpg").read_bytes()).hexdigest() == clean
    assert tool.main(["--apply"]) == 0
    assert "stripped 0, already clean 2" in capsys.readouterr().out


def test_the_backfill_warns_when_a_rewritten_file_has_another_hard_link(mpo_backfill, capsys):
    tool, d = mpo_backfill
    other = d / "fastdl-copy.jpg"
    os.link(d / "000001.jpg", other)
    assert tool.main(["--apply"]) == 0
    out = capsys.readouterr().out
    assert "000001.jpg had 2 hard links" in out
    assert b"Exif\x00\x00" in other.read_bytes()                     # the other link really is left behind
    assert out.count("warning:") == 1                                 # the clean file draws none


# ── animated PNG and GIF ──────────────────────────────────────────────────
def _apng(orientation=1) -> bytes:
    """Two frames, with GPS in an eXIf chunk and XMP and a note in text chunks."""
    from PIL import PngImagePlugin
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", "home address")
    info.add_itxt("XML:com.adobe.xmp", "<x:xmpmeta/>")
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), (200, 10, 10)).save(
        buf, "PNG", save_all=True, append_images=[Image.new("RGB", (40, 20), (10, 10, 200))],
        exif=_exif(orientation), pnginfo=info)
    return buf.getvalue()


def _frames(path):
    with Image.open(path) as im:
        out = []
        for i in range(im.n_frames):
            im.seek(i)
            out.append(im.convert("RGBA").tobytes())
        return out


def test_the_apng_fixture_is_animated_and_carries_gps(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_apng())
    data = p.read_bytes()
    assert b"eXIf" in data and b"tEXt" in data and b"iTXt" in data and b"acTL" in data
    with Image.open(p) as im:
        assert im.format == "PNG" and im.n_frames == 2 and im.getexif().get_ifd(GPS_IFD)


def test_an_apng_loses_its_exif_and_text_and_keeps_every_frame(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_apng() + b"trailing bytes")
    frames = _frames(p)
    assert photos.carries_metadata(p) is True
    assert photos.strip_metadata(p) is True
    data = p.read_bytes()
    for chunk in (b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"home address", b"trailing bytes"):
        assert chunk not in data
    assert data.endswith(b"IEND\xaeB`\x82")
    with Image.open(p) as im:
        assert im.n_frames == 2 and dict(im.getexif()) == {} and "exif" not in im.info
    assert _frames(p) == frames
    assert photos.carries_metadata(p) is False and photos.strip_metadata(p) is False


def test_a_rotated_apng_is_refused_not_published_sideways(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_apng(orientation=6))
    want = p.read_bytes()
    with pytest.raises(ValueError):
        photos.strip_metadata(p)
    assert p.read_bytes() == want and not list(tmp_path.glob("*.strip"))


def _gif(animated=True) -> bytes:
    buf = io.BytesIO()
    first = Image.new("RGB", (10, 10), (200, 10, 10))
    if animated:
        first.save(buf, "GIF", save_all=True, append_images=[Image.new("RGB", (10, 10), (10, 10, 200))],
                   comment=b"home address", loop=0, duration=100)
    else:
        first.save(buf, "GIF", comment=b"home address")
    data = buf.getvalue()
    packet = b"<x:xmpmeta/>"
    xmp = b"\x21\xff\x0bXMP DataXMP" + bytes([len(packet)]) + packet + b"\x00"
    return data[:-1] + xmp + data[-1:] + b"after the trailer"


@pytest.mark.parametrize("animated", [True, False])
def test_a_gif_loses_its_comment_and_xmp_and_keeps_its_frames_and_loop(tmp_path, animated):
    p = tmp_path / "g.gif"
    p.write_bytes(_gif(animated))
    before = p.read_bytes()
    assert b"home address" in before and b"XMP DataXMP" in before   # control: the fixture carries them
    with Image.open(p) as im:
        assert im.n_frames == (2 if animated else 1)
    frames = _frames(p)
    assert photos.carries_metadata(p) is True
    assert photos.strip_metadata(p) is True
    data = p.read_bytes()
    assert b"home address" not in data and b"XMP" not in data and b"after the trailer" not in data
    assert data.endswith(b";")
    assert (b"NETSCAPE2.0" in data) == (b"NETSCAPE2.0" in before)
    assert _frames(p) == frames
    assert photos.strip_metadata(p) is False


def test_a_malformed_gif_is_refused_not_guessed_at(tmp_path):
    p = tmp_path / "g.gif"
    p.write_bytes(_gif()[:-40])
    with pytest.raises(ValueError):
        photos.strip_metadata(p)


@pytest.mark.parametrize("name,body,frames", [("anim.png", _apng, 2), ("anim.gif", _gif, 2)])
def test_an_animated_upload_is_stored_without_its_metadata(client, fake_db, photo_dir, name, body, frames):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": (name, body())}, headers=JSON)
    assert r.json()["ok"]
    ext = name.rsplit(".", 1)[1]
    [stored] = [p for p in photo_dir.iterdir() if p.suffix == f".{ext}" and "-thumb" not in p.name]
    data = stored.read_bytes()
    assert b"eXIf" not in data and b"home address" not in data and b"XMP" not in data
    with Image.open(stored) as im:
        assert im.n_frames == frames


def test_a_rotated_apng_upload_is_refused(client, fake_db, photo_dir):
    _roster(fake_db, IDENT)
    sign_in(client, PLAYER)
    r = client.post("/gallery/upload", files={"file": ("anim.png", _apng(orientation=6))}, headers=JSON)
    assert r.status_code == 400
    assert not any(w[0].startswith("INSERT INTO lan_photos") for w in fake_db.writes)
    assert list(photo_dir.iterdir()) == []
