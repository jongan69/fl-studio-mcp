"""Read-only exact check of copied note events from one saved FL pattern lane."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from fl_studio_mcp.tools.playlist import _VERSION, _events, _read_project

_NOTE_SIZE = 24
_MAX_NOTES = 100_000
_NOTE_COLOR_AFTER_CHANNEL = 17


def _lane(raw: bytes, pattern: int, channel: int) -> tuple[int, list[bytes]]:
    if type(pattern) is not int or not 1 <= pattern <= 999:
        raise ValueError("Choose a one-based FL pattern ID from 1 to 999")
    if type(channel) is not int or not 0 <= channel <= 999:
        raise ValueError("Choose a zero-based FL global channel ID from 0 to 999")
    _, form, header_channels, ppq = struct.unpack_from("<IHHH", raw, 4)
    if form != 0 or not 24 <= ppq <= 960:
        raise ValueError("Unsupported FLP format or PPQ")
    anchors = set()
    versions = []
    current = None
    block = None
    for event, offset, size in _events(raw):
        if event == 199:
            versions.append(raw[offset : offset + size])
        elif event == 64:
            identity = struct.unpack_from("<H", raw, offset)[0]
            if identity in anchors:
                raise ValueError("Duplicate global channel ID")
            anchors.add(identity)
            current = None
        elif event == 65:
            current = struct.unpack_from("<H", raw, offset)[0]
        elif event in (99, 233, 236):
            current = None
        elif event == 224 and current == pattern:
            if block is not None or size % _NOTE_SIZE or size // _NOTE_SIZE > _MAX_NOTES:
                raise ValueError("Ambiguous or unsupported pattern note block")
            block = (offset, size)
    if versions != [_VERSION]:
        raise ValueError("Only the verified FL Studio 26.1.7.5421 note layout is accepted")
    if header_channels != len(anchors) or channel not in anchors:
        raise ValueError("Selected channel not found in the native project header")
    if block is None:
        return ppq, []
    offset, size = block
    lane = []
    for at in range(offset, offset + size, _NOTE_SIZE):
        _, _, instrument, length, pitch = struct.unpack_from("<IHHIH", raw, at)
        if instrument not in anchors:
            raise ValueError("Saved note refers to an unknown channel")
        if instrument != channel:
            continue
        if not length or pitch > 131:
            raise ValueError("Unsupported timing or pitch in the selected lane")
        # Normalize only the routing field; all performance bytes stay exact.
        lane.append(raw[at:at + 6] + raw[at + 8:at + _NOTE_SIZE])
    return ppq, sorted(lane)


def verify_saved_note_transfer(
    source_project: str,
    target_project: str,
    source_pattern: int,
    source_channel: int,
    target_pattern: int,
    target_channel: int,
) -> dict:
    """Check whether a nonempty native FL pattern lane survived copying exactly.

    Uses explicit FL pattern IDs and global channel IDs on supported saved
    FLPs. Compares each note's start, length, key, velocity and remaining
    performance bytes, excluding its channel ID. Reports a MIDI-import
    marker difference separately from an exact transfer. Does not write, audition, or
    verify plugin state, audio pitch, automation, Playlist placement or tuning.
    """
    a, before = _read_project(source_project)
    b, after = _read_project(target_project)
    ppq, expected = _lane(before, source_pattern, source_channel)
    ppq_after, observed = _lane(after, target_pattern, target_channel)
    if ppq != ppq_after:
        raise ValueError("Compare projects at the same PPQ; rescaling is not an exact copy")
    if not expected:
        raise ValueError("Select a nonempty source note lane")
    if _read_project(str(a))[1] != before or _read_project(str(b))[1] != after:
        raise ValueError("Project bytes changed during the comparison")

    def describe(p: Path, raw: bytes, pattern: int, channel: int, lane: list[bytes]) -> dict:
        return {
            "path": str(p), "project_sha256": hashlib.sha256(raw).hexdigest(),
            "pattern": pattern, "channel": channel, "notes": len(lane),
            "note_content_sha256": hashlib.sha256(b"".join(lane)).hexdigest(),
        }

    def without_import_marker(lane: list[bytes]) -> list[bytes]:
        i = _NOTE_COLOR_AFTER_CHANNEL
        # The high bit is an import marker. Preserve all seven low bits,
        # including color/MIDI channel, and all other note bytes.
        return sorted(row[:i] + bytes([row[i] & 0x7f]) + row[i + 1:] for row in lane)

    exact = expected == observed
    notes_match = exact or without_import_marker(expected) == without_import_marker(observed)
    kind = "exact" if exact else "midi_import_marker_only" if notes_match else "different"
    return {
        "source": describe(a, before, source_pattern, source_channel, expected),
        "target": describe(b, after, target_pattern, target_channel, observed),
        "ppq": ppq,
        "exact_transfer": exact,
        "performance_transfer": notes_match,
        "comparison": kind,
        "scope": "Saved note bytes only; patches, routing, placement and audio are separate.",
    }
