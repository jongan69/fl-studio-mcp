"""Copy notes to an empty native generator lane in a saved FLP copy."""

from __future__ import annotations

import hashlib
import struct
from itertools import groupby

from fl_studio_mcp.tools.audio_insert import (
    _event_positions,
    _publish_verified,
    _signature,
    _variable,
)
from fl_studio_mcp.tools.note_transfer import _MAX_NOTES, _NOTE_SIZE, _lane
from fl_studio_mcp.tools.playlist import _BYTE_LIMIT, _events, _read_project


def _note_event(raw, pattern):
    active = None
    found = []
    for key, start, offset, end in _event_positions(raw):
        if key in (64, 99, 233, 236):
            active = None
        if key == 65:
            active = struct.unpack_from("<H", raw, offset)[0]
        if key == 224 and active == pattern:
            found.append((start, offset, end))
    if len(found) != 1:
        raise ValueError("Use one existing, nonempty pattern note event")
    return found[0]


def _require_generators(raw, lanes):
    types = {lane: [] for lane in lanes}
    current = None
    for key, offset, size in _events(raw):
        if key in (65, 99, 233, 236):
            current = None
        if key == 64:
            current = struct.unpack_from("<H", raw, offset)[0]
        if key == 21 and current in types:
            types[current].append(raw[offset:offset + size])
    if any(t != [b"\x02"] for t in types.values()):
        raise ValueError("Both lanes must be existing native generator channels")


def layer_saved_pattern_notes(
    project: str,
    pattern: int,
    source_channel: int,
    target_channel: int,
    output: str | None = None,
    preview_token: str | None = None,
) -> dict:
    """Preview or copy one native pattern lane to an empty existing generator.

    Writes only to a fresh sibling FLP when the preview token matches. The
    destination must be empty in this exact pattern. Both plugins must already
    exist; the source notes, pitch, timing, velocity, and other performance
    bytes stay intact. No automatic octave shift, placement or plugin creation.
    """
    if source_channel == target_channel:
        raise ValueError("Select two different generator lanes")
    source, raw = _read_project(project)
    ppq, source_notes = _lane(raw, pattern, source_channel)
    _, target_notes = _lane(raw, pattern, target_channel)
    _require_generators(raw, (source_channel, target_channel))
    if not source_notes or target_notes:
        raise ValueError("Choose a nonempty source and an empty target in this pattern")
    start, offset, end = _note_event(raw, pattern)
    original = [raw[i:i + _NOTE_SIZE] for i in range(offset, end, _NOTE_SIZE)]
    def tick(note):
        return struct.unpack_from("<I", note)[0]
    if any(tick(a) > tick(b) for a, b in zip(original, original[1:])):
        raise ValueError("The native note event is not in chronological order")
    target_id = struct.pack("<H", target_channel)
    copied = [
        note[:6] + target_id + note[8:] for note in original
        if struct.unpack_from("<H", note, 6)[0] == source_channel
    ]
    if len(original) + len(copied) > _MAX_NOTES:
        raise ValueError("Pattern note count would exceed the supported limit")
    copies_by_tick = {t: list(group) for t, group in groupby(copied, key=tick)}
    expected = []
    for t, group in groupby(original, key=tick):
        existing = list(group)
        at = next((i for i, note in enumerate(existing)
                   if struct.unpack_from("<H", note, 6)[0] < target_channel), len(existing))
        expected.extend(existing[:at] + copies_by_tick.get(t, []) + existing[at:])
    updated = raw[:start] + _variable(224, b"".join(expected)) + raw[end:]
    if len(updated) > _BYTE_LIMIT:
        raise ValueError("Output would exceed the supported FLP file size")
    updated = updated[:18] + struct.pack("<I", len(updated) - 22) + updated[22:]
    receipt = {
        "source_sha256": hashlib.sha256(raw).hexdigest(), "pattern": pattern,
        "source_channel": source_channel, "target_channel": target_channel,
        "copied_note_count": len(copied), "ppq": ppq, "native_reopen_verified": False,
    }
    token = _signature(receipt)
    if output is None:
        return {"status": "preview", "preview_token": token, **receipt}
    if preview_token != token:
        raise ValueError("Preview is missing, stale or for a different channel pair")
    new_ppq, updated_source = _lane(updated, pattern, source_channel)
    _, updated_target = _lane(updated, pattern, target_channel)
    new_start, _, new_end = _note_event(updated, pattern)
    if (new_ppq != ppq or updated[22:new_start] != raw[22:start] or updated[new_end:] != raw[end:]
            or updated_source != source_notes or updated_target != source_notes):
        raise RuntimeError("Saved-copy reparse did not confirm unchanged routing and exact notes")
    dest = _publish_verified(source, raw, updated, output, [])
    return {"status": "saved_copy_verified", "output": dest,
            "output_sha256": hashlib.sha256(updated).hexdigest(), **receipt}
