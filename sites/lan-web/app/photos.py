"""Gallery thumbnails.

The originals are phone photos — the three filed at Philly average 12 MB — and
the site's grid was loading every one of them at full size. A thumbnail is
generated next to the original on upload.

Everything here is best-effort on purpose: Pillow is an optional dependency and
a thumbnail is a nicety, so a failure must never cost someone their upload. When
there is no thumbnail the API omits the field and the grid falls back to the
original, which is exactly the behaviour that existed before."""
from __future__ import annotations

from pathlib import Path

from .config import settings

# jpeg for photographs; the source may be webp/png but the thumb needn't match.
THUMB_SUFFIX = "-thumb.jpg"


def thumb_path(stored_name: str) -> Path:
    """Where a given photo's thumbnail lives, whether or not it exists."""
    stem = Path(stored_name).stem
    return Path(settings.photo_dir) / f"{stem}{THUMB_SUFFIX}"


def make(stored_name: str) -> bool:
    """Generate the thumbnail. False if it could not be made, never raises."""
    src = Path(settings.photo_dir) / stored_name
    if not src.is_file():
        return False
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return False
    try:
        with Image.open(src) as im:
            # Phone photos carry rotation in EXIF; without this the thumb is
            # sideways while the full-size view looks right.
            im = ImageOps.exif_transpose(im)
            im.thumbnail((settings.photo_thumb_px, settings.photo_thumb_px))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            im.save(thumb_path(stored_name), "JPEG", quality=82, optimize=True)
        return True
    except Exception:
        return False


# Pillow format names for the extensions the gallery accepts. MPO is a phone JPEG
# with a second frame appended; it is flattened to its first frame on upload.
IMAGE_FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "GIF"}


def image_check(path) -> bool | None:
    """True if the file decodes as an accepted image, False if not, None if
    Pillow is missing. Unlike the thumbnail, this one is not optional."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as im:
            fmt = im.format
            im.verify()
        return fmt in IMAGE_FORMATS
    except Exception:
        return False


# Formats that can carry EXIF or XMP and that Pillow writes back faithfully. GIF has neither.
_STRIP_FORMATS = {"JPEG", "PNG", "WEBP"}
_META_KEYS = ("exif", "xmp", "XML:com.adobe.xmp", "comment", "photoshop", "Raw profile type exif")


def _carries(im, exif) -> bool:
    return bool(exif) or any(k in im.info for k in _META_KEYS)


# Pillow reads only the first image of a JPEG, so metadata in anything appended
# after it (a second frame, a preview) is found by scanning the raw bytes.
_RAW_META = (b"Exif\x00\x00", b"http://ns.adobe.com/xap/1.0/", b"MPF\x00")


def _needs_strip(path, im, exif) -> bool:
    if im.format == "MPO" or _carries(im, exif):
        return True
    if im.format != "JPEG":
        return False
    data = Path(path).read_bytes()
    return any(m in data for m in _RAW_META)


_WEBP_META = (b"EXIF", b"XMP ")
_VP8X_META_FLAGS = 0x08 | 0x04  # the EXIF and XMP bits


def _webp_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    """A WebP file's RIFF chunks as (fourcc, payload). Raises ValueError on any
    framing it cannot account for, so a malformed file is refused, not guessed at."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a WebP file")
    end = 8 + int.from_bytes(data[4:8], "little")
    if end > len(data):
        raise ValueError("WebP file is truncated")
    out, i = [], 12
    while i < end:
        if i + 8 > end:
            raise ValueError("WebP chunk header is truncated")
        size = int.from_bytes(data[i + 4:i + 8], "little")
        body = data[i + 8:i + 8 + size]
        if len(body) != size:
            raise ValueError("WebP chunk is truncated")
        out.append((data[i:i + 4], body))
        i += 8 + size + (size & 1)
    return out


def _webp_orientation(exif: bytes) -> int:
    from PIL import Image
    ex = Image.Exif()
    ex.load(exif[6:] if exif.startswith(b"Exif\x00\x00") else exif)
    return ex.get(0x0112, 1) or 1


def _animated_webp_strip(path: Path, write: bool) -> bool:
    """Drop the EXIF and XMP chunks of an animated WebP without decoding a frame,
    which Pillow cannot re-encode faithfully. Refuses (ValueError) a rotated one,
    since the frames cannot be turned upright losslessly."""
    data = path.read_bytes()
    chunks = _webp_chunks(data)
    meta = [body for cc, body in chunks if cc in _WEBP_META]
    if not meta:
        return False
    if not write:
        return True
    for cc, body in chunks:
        if cc == b"EXIF" and _webp_orientation(body) != 1:
            raise ValueError("a rotated animated WebP cannot be stripped losslessly")
    parts = []
    for cc, body in chunks:
        if cc in _WEBP_META:
            continue
        if cc == b"VP8X" and body:
            body = bytes([body[0] & ~_VP8X_META_FLAGS & 0xFF]) + body[1:]
        parts.append(cc + len(body).to_bytes(4, "little") + body + (b"\x00" if len(body) & 1 else b""))
    payload = b"WEBP" + b"".join(parts)
    tmp = path.with_name(path.name + ".strip")
    try:
        tmp.write_bytes(b"RIFF" + len(payload).to_bytes(4, "little") + payload)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(path)
    return True


def carries_metadata(path) -> bool | None:
    """Whether strip_metadata would rewrite this file; None if Pillow is missing."""
    try:
        from PIL import Image
    except ImportError:
        return None
    with Image.open(path) as im:
        animated = getattr(im, "n_frames", 1) > 1
        if im.format == "WEBP" and animated:
            return _animated_webp_strip(Path(path), write=False)
        if im.format == "MPO":
            return True
        if im.format not in _STRIP_FORMATS or animated:
            return False
        return _needs_strip(path, im, im.getexif())


def strip_metadata(path) -> bool | None:
    """Rewrite the image in place without EXIF, XMP or comments (a phone photo's
    GPS position among them), turning it upright first since the orientation tag
    goes too. An animated WebP loses its metadata chunks with its frames untouched.
    An MPO is rewritten as a plain JPEG of its first frame, since every later frame
    carries its own EXIF. True if rewritten, False if there was nothing to strip or the format is left
    alone (GIF, other animations), None if Pillow is missing."""
    try:
        from PIL import Image, ImageOps, JpegImagePlugin
    except ImportError:
        return None
    path = Path(path)
    with Image.open(path) as im:
        fmt = im.format
        animated = getattr(im, "n_frames", 1) > 1
        if fmt == "WEBP" and animated:
            im.close()
            return _animated_webp_strip(path, write=True)
        if fmt == "MPO":
            im.seek(0)
        elif fmt not in _STRIP_FORMATS or animated:
            return False
        exif = im.getexif()
        if not _needs_strip(path, im, exif):
            return False
        upright = exif.get(0x0112, 1) in (None, 1)
        im.load()
        out = im if upright else ImageOps.exif_transpose(im)
        keep = {k: im.info[k] for k in ("icc_profile", "transparency", "dpi") if k in im.info}
        out.info = dict(keep)
        params = dict(keep, exif=b"")
        if fmt == "JPEG":
            # An unrotated JPEG keeps its own quantisation, so stripping costs no quality.
            if upright:
                params.update(quality="keep", subsampling="keep")
            else:
                params["quality"] = 95
        elif fmt == "MPO":
            # Pillow refuses quality="keep" for MPO, so pass the same tables by hand.
            if upright:
                params.update(qtables=im.quantization, subsampling=JpegImagePlugin.get_sampling(im))
            else:
                params["quality"] = 95
        elif fmt == "WEBP":
            params["quality"] = 95
        tmp = path.with_name(path.name + ".strip")
        try:
            out.save(tmp, format="JPEG" if fmt == "MPO" else fmt, **params)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)
    return True


def has_thumb(stored_name: str) -> bool:
    return bool(stored_name) and thumb_path(stored_name).is_file()
