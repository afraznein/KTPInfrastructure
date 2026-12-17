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


# Pillow format names for the extensions the gallery accepts.
IMAGE_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}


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


def carries_metadata(path) -> bool | None:
    """Whether strip_metadata would rewrite this file; None if Pillow is missing."""
    try:
        from PIL import Image
    except ImportError:
        return None
    with Image.open(path) as im:
        if im.format not in _STRIP_FORMATS or getattr(im, "n_frames", 1) > 1:
            return False
        return _carries(im, im.getexif())


def strip_metadata(path) -> bool | None:
    """Rewrite the image in place without EXIF, XMP or comments (a phone photo's
    GPS position among them), turning it upright first since the orientation tag
    goes too. True if rewritten, False if there was nothing to strip or the format
    is left alone, None if Pillow is missing."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None
    path = Path(path)
    with Image.open(path) as im:
        fmt = im.format
        if fmt not in _STRIP_FORMATS or getattr(im, "n_frames", 1) > 1:
            return False
        exif = im.getexif()
        if not _carries(im, exif):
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
        elif fmt == "WEBP":
            params["quality"] = 95
        tmp = path.with_name(path.name + ".strip")
        try:
            out.save(tmp, format=fmt, **params)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)
    return True


def has_thumb(stored_name: str) -> bool:
    return bool(stored_name) and thumb_path(stored_name).is_file()
