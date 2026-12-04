"""Moving an upload from the request onto disk without holding it in memory.

Every function here blocks, so routes call them through run_in_threadpool: the
service runs one worker, and a demo being zipped on the event loop stalls every
other request."""
from __future__ import annotations

import os
import tempfile
import time
import zipfile
from pathlib import Path

CHUNK = 1024 * 1024


class TooLarge(Exception):
    pass


def spool(src, dest_dir, max_bytes: int) -> tuple[Path, int]:
    """Copy a file object into a temp file in dest_dir, chunk by chunk.

    Raises TooLarge past max_bytes. The temp file sits beside its final home so
    the later rename never crosses a filesystem; it is removed on any failure."""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=dest, suffix=".part")
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise TooLarge
                out.write(chunk)
    except BaseException:
        discard(name)
        raise
    return Path(name), size


def discard(path) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def starts_with(path, magic: bytes) -> bool:
    with open(path, "rb") as f:
        return f.read(len(magic)) == magic


DEMO_MAGIC = b"HLDEMO"
# A zip of one match is a handful of files; more than this is not a demo upload.
ZIP_MEMBERS_MAX = 16


def demo_kind(path) -> str | None:
    """'dem' for a GoldSrc demo, 'zip' for an archive holding nothing but demos,
    None for anything else. The stored file becomes a public download, so the
    name and the extension are not evidence of what it is."""
    if starts_with(path, DEMO_MAGIC):
        return "dem"
    try:
        with zipfile.ZipFile(path) as z:
            members = [m for m in z.infolist() if not m.is_dir()]
            if not members or len(members) > ZIP_MEMBERS_MAX:
                return None
            for m in members:
                with z.open(m) as f:
                    if f.read(len(DEMO_MAGIC)) != DEMO_MAGIC:
                        return None
    except Exception:
        return None
    return "zip"


def place(tmp, final) -> None:
    os.replace(tmp, final)


def zip_into(tmp, final, arcname: str) -> None:
    """Zip the spooled file under its original name, then drop the spool."""
    try:
        with zipfile.ZipFile(final, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(tmp, arcname=arcname)
    except BaseException:
        discard(final)
        raise
    finally:
        discard(tmp)


def sweep_parts(dest_dir, max_age: int = 3600) -> int:
    """Remove spool files a dead process left behind; a live upload's is newer."""
    cutoff, n = time.time() - max_age, 0
    for p in Path(dest_dir).glob("*.part"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
                n += 1
        except FileNotFoundError:
            pass
    return n
