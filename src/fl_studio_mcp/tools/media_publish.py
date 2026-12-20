"""No-clobber publication for generated media, including external exFAT drives.

Project/session writes deliberately retain their stricter native mechanisms.
"""

from __future__ import annotations

import errno
import os
import shutil
import sys
from pathlib import Path
from typing import Callable

_UNSUPPORTED = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV}


def _unsupported(exc: OSError) -> bool:
    return exc.errno in _UNSUPPORTED or getattr(exc, "winerror", None) in (1, 50)


def _copy_exclusively(source: Path, destination: Path) -> None:
    # The exclusive create is atomic, even if the following write is not.
    # Refuse to delete a path that no longer identifies the file we created.
    identity = None
    try:
        with source.open("rb") as inp, destination.open("xb") as out:
            identity = os.fstat(out.fileno())
            shutil.copyfileobj(inp, out, length=1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
            if out.tell() != os.fstat(inp.fileno()).st_size:
                raise OSError("Published file length does not match validated media")
    except BaseException:
        if identity is not None:
            try:
                observed = destination.stat(follow_symlinks=False)
                if os.path.samestat(identity, observed):
                    destination.unlink()
            except OSError:
                # An interrupted file may remain; never report it as ready.
                pass
        raise


def publish_media_file(source: Path, destination: Path) -> None:
    """Publish verified media without replacing any pre-existing destination."""
    if source.is_symlink() or not source.is_file():
        raise ValueError("Media publication accepts only a verified regular staged file")
    try:
        os.link(source, destination)
    except OSError as exc:
        if not _unsupported(exc):
            raise
        _copy_exclusively(source, destination)



def staged_media_files(directory: Path) -> set[Path]:
    """Ignore only macOS's AppleDouble metadata for a known sibling file."""
    files = set(directory.iterdir())
    if sys.platform != "darwin":
        return files
    payload = set(files)
    for p in files:
        if p.name.startswith("._") and p.with_name(p.name[2:]) in files:
            if not p.is_symlink() and p.is_file() and p.stat().st_size <= 128 * 1024:
                with p.open("rb") as sidecar:
                    if sidecar.read(4) == b"\x00\x05\x16\x07":
                        payload.remove(p)
    return payload

def publish_media_bundle(
    source: Path, destination: Path, receipt: str, exclusive_rename: Callable,
) -> None:
    """Commit either by native exclusive rename or by writing a receipt last."""
    contents = sorted(staged_media_files(source))
    commit_marker = source / receipt
    if commit_marker not in contents or any(p.is_symlink() or not p.is_file() for p in contents):
        raise ValueError("Media bundle requires regular staged files and a receipt")
    try:
        exclusive_rename(source, destination)
        return
    except OSError as exc:
        if not _unsupported(exc):
            raise
    destination.mkdir()  # exclusive reservation: never empty, replace, or adopt an existing folder
    for p in contents:
        if p != commit_marker:
            _copy_exclusively(p, destination / p.name)
    # A crash before this point intentionally leaves an incomplete bundle, never a valid receipt.
    _copy_exclusively(commit_marker, destination / receipt)
