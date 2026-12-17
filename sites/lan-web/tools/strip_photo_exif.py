#!/usr/bin/env python3
"""Strip EXIF, XMP and comments from gallery originals uploaded before uploads
were stripped on arrival. Each photo is turned upright first, as on upload.
An animated WebP loses its EXIF and XMP chunks with its frames untouched; a
rotated one cannot be, so it is reported as failed and left as it is.

Lists what it would change unless --apply is given. Re-runnable: a clean file
is left alone.

  python tools/strip_photo_exif.py [--apply]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, photos  # noqa: E402


def main(argv=None) -> int:
    apply = "--apply" in (sys.argv[1:] if argv is None else argv)
    rows = db.query_all("SELECT id, stored_name FROM lan_photos ORDER BY id")
    changed = clean = failed = 0
    for r in rows:
        name = r["stored_name"]
        if not name or name == "pending":
            continue
        path = Path(photos.settings.photo_dir) / name
        try:
            if not path.is_file():
                print(f"  ? {r['id']:>4} {name} (file missing)")
                failed += 1
                continue
            dirty = photos.carries_metadata(path)
            if dirty is None:
                print("Pillow is not installed; nothing can be checked.")
                return 2
            if not dirty:
                clean += 1
                continue
            if apply:
                photos.strip_metadata(path)
            print(f"  {'-' if apply else '*'} {r['id']:>4} {name}")
            changed += 1
        except Exception as e:
            print(f"  ! {r['id']:>4} {name} {type(e).__name__}")
            failed += 1
    verb = "stripped" if apply else "would strip"
    print(f"{verb} {changed}, already clean {clean}, failed {failed}, of {len(rows)} rows"
          + ("" if apply else " (dry run: pass --apply to write)"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
