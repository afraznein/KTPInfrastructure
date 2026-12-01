"""Moving an upload from the request onto disk without holding it in memory.

Every function here blocks, so routes call them through run_in_threadpool: the
service runs one worker, and a demo being zipped on the event loop stalls every
other request."""
from __future__ import annotations

import os
import tempfile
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


def place(tmp, final) -> None:
    os.replace(tmp, final)


def zip_into(tmp, final, arcname: str) -> None:
    """Zip the spooled file under its original name, then drop the spool."""
    try:
        with zipfile.ZipFile(final, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(tmp, arcname=arcname)
    finally:
        discard(tmp)
