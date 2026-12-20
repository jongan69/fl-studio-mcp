"""Narrow local macOS Fruity Convolver IR relink for verified saved FLP state."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from fl_studio_mcp.tools.audio_insert import _event_positions, _publish_verified, _signature, _variable
from fl_studio_mcp.tools.playlist import _parse, _read_project
from fl_studio_mcp.tools.stem_separation import _pcm, _sha256

_PLUGIN_NAME = "Fruity Convolver\0".encode("utf-16le")
_STOCK = b"%FLStudioFactoryData%/Data/Patches/Impulses/Default.wav"
_STATE_WITHOUT_PATH = {
    "21a8b39505bf240770fde973b241c56a14fc3a2c9502dcd89affda2aa34e11aa",
    "92e4d7557a3dd484de7e97fe6b5486520e6765e9e85513595bd88566b2590e56",
}


def _plain_relative_wave(link: bytes) -> bool:
    return (len(link) <= 127 and link.isascii() and link.decode("ascii").isprintable()
            and link.lower().endswith(b".wav") and not link.startswith((b".", b"%", b"~"))
            and not any(c in link for c in (b"/", b"\\", b":")))


def _slot(raw):
    candidates = []
    seen = 0
    data = list(_event_positions(raw))
    for i, (key, start, pos, end) in enumerate(data):
        if key != 213 or i < 6:
            continue
        context = data[i - 6:i]
        if tuple(event[0] for event in context) != (236, 201, 212, 155, 128, 41):
            continue
        _, _, name_pos, name_end = context[1]
        if raw[name_pos:name_end] != _PLUGIN_NAME:
            continue
        seen += 1
        block = raw[pos:end]
        if len(block) < 25:
            continue
        length = block[21]
        old = block[22:22 + length]
        if (not 1 <= length <= 127 or len(old) != length
                or not (old == _STOCK or _plain_relative_wave(old)
                        or (old.isascii() and old.startswith(b"/") and old.endswith(b".wav")))
                or hashlib.sha256(block[:21] + block[22 + length:]).hexdigest()
                   not in _STATE_WITHOUT_PATH):
            continue
        candidates.append((start, pos, end, old))
    if seen != 1 or len(candidates) != 1:
        raise ValueError("Use exactly one preloaded Fruity Convolver with the qualified scratch state")
    return candidates[0]


def relink_saved_convolver_impulse(
    project: str,
    impulse_wav: str,
    output: str | None = None,
    preview_sha256: str | None = None,
    sibling_relative: bool = False,
) -> dict:
    """Preview or retarget one verified Fruity Convolver IR in a new sibling FLP.

    Supports only the qualified macOS FL 26.1.7 scratch state. The local
    mono/stereo PCM16 WAV must have an ASCII absolute path no longer than
    127 bytes. Does not load a plugin or modify its wet, dry, delay or EQ.
    With sibling_relative=True, the WAV must already be an ordinary sibling
    of the FLP. This records a plain basename, never a parent or macro path.
    Does not copy the IR into the project folder.
    """
    source, raw = _read_project(project)
    ppq, channels, rows = _parse(raw)
    start, offset, end, old = _slot(raw)
    ir = Path(impulse_wav).expanduser().resolve(strict=True)
    uri = str(ir)
    if sibling_relative:
        entered = Path(impulse_wav).expanduser().absolute()
        if (ir.parent != source.parent or entered.parent.resolve() != source.parent
                or entered.is_symlink() or not _plain_relative_wave(ir.name.encode())):
            raise ValueError("Use a regular direct sibling WAV with a portable ASCII name")
        stored_link = ir.name
    else:
        if (not uri.isascii() or not uri.isprintable() or not uri.startswith("/")
                or len(uri.encode()) > 127 or ir.suffix != ".wav"):
            raise ValueError("Use a .wav with a printable ASCII absolute path of at most 127 bytes")
        stored_link = uri
    with _pcm(ir) as audio:
        n = audio.getnframes()
        if not 221 <= n <= 88200 or len(audio.readframes(n)) != 2 * n * audio.getnchannels():
            raise ValueError("Use a complete 44.1 kHz PCM16 IR from 5 milliseconds to 2 seconds")
    digest = _sha256(ir)
    receipt = {
        "source_sha256": hashlib.sha256(raw).hexdigest(), "old_impulse": old.decode("ascii"),
        "new_impulse": stored_link, "impulse_sha256": digest,
        "sibling_relative": sibling_relative, "native_reopen_verified": False,
    }
    token = _signature(receipt)
    if output is None:
        return {"status": "preview", "preview_sha256": token, **receipt}
    if token != preview_sha256:
        raise ValueError("IR preview is missing or stale")
    link = stored_link.encode("ascii")
    if old == link:
        raise ValueError("Project already refers to that impulse")
    block = raw[offset:offset + 21] + bytes([len(link)]) + link + raw[offset + 22 + len(old):end]
    new = raw[:start] + _variable(213, block) + raw[end:]
    new = new[:18] + struct.pack("<I", len(new) - 22) + new[22:]
    new_start, _, new_end, observed = _slot(new)
    new_ppq, new_channels, new_rows = _parse(new)
    if (observed != link or new[22:new_start] != raw[22:start] or new[new_end:] != raw[end:]
            or (ppq, channels, [r[1:] for r in rows]) != (
                new_ppq, new_channels, [r[1:] for r in new_rows])):
        raise RuntimeError("Reparse detected a change outside the intended impulse link")
    if (Path(impulse_wav).expanduser().resolve(strict=True) != ir or _sha256(ir) != digest
            or (sibling_relative and Path(impulse_wav).expanduser().is_symlink())):
        raise ValueError("Impulse WAV changed after preview")
    dest = _publish_verified(source, raw, new, output, [])
    return {"status": "saved_copy_verified", "output": dest,
            "output_sha256": hashlib.sha256(new).hexdigest(), **receipt}
