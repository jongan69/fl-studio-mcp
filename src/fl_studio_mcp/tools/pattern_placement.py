"""Guarded copy-only placement of saved native note patterns."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from fl_studio_mcp.tools.audio_insert import _event_positions, _publish_verified, _signature, _variable
from fl_studio_mcp.tools.playlist import _BYTE_LIMIT, _CHANNEL_LIMIT, _STRIDE, _parse, _read_project

# FL Studio 26.1.7.5421 native ungrouped, untrimmed Pattern Clip
# payload after position, pattern reference, length and track.
_NEUTRAL_TAIL_SHA256 = "0a455237e122acef9c96559ec74dc1219cf94ff4424d175106b8f2fbd1c7a1bd"


@dataclass(frozen=True)
class PatternPlacement:
    pattern: int
    bar: int
    bars: int
    track: int


def _notes_by_pattern(raw, channels):
    active, snapshots = None, {}
    for key, _, offset, end in _event_positions(raw):
        if key in (64, 99, 233, 236):
            active = None
        if key == 65:
            active = int.from_bytes(raw[offset:end], "little")
        if key != 224:
            continue
        if active is None or active in snapshots or (end - offset) % 24:
            raise ValueError("Ambiguous native note data")
        extent, count = 0, 0
        for index in range(offset, end, 24):
            start, _, channel, length, pitch = struct.unpack_from("<IHHIH", raw, index)
            if channel not in channels or not length or pitch > 131:
                raise ValueError("Unsupported native note performance")
            extent = max(extent, start + length)
            count += 1
        snapshots[active] = (count, extent)
    return snapshots


def place_saved_note_patterns(
    project: str,
    donor_project: str,
    donor_clip_index: int,
    placements: list[PatternPlacement],
    output: str | None = None,
    preview_token: str | None = None,
) -> dict:
    """Preview or place up to 24 existing, unplaced note patterns into a fresh sibling FLP.

    Uses one matching-version, matching-PPQ native untrimmed Pattern Clip as
    a placement-template check. Offsets are one-based bars/tracks. Does not
    create patterns, alter notes, assign plugins or open FL Studio.
    """
    if not 1 <= len(placements) <= 24 or type(donor_clip_index) is not int or donor_clip_index < 1:
        raise ValueError("Provide a valid donor clip index and 1–24 pattern placements")
    source, raw = _read_project(project)
    donor, donor_raw = _read_project(donor_project)
    if source == donor:
        raise ValueError("Use a separate saved donor project")
    ppq, channels, rows = _parse(raw, inspect_initial_meter=True)
    donor_ppq, donor_channels, donor_rows = _parse(donor_raw, inspect_initial_meter=True)
    if ppq != donor_ppq or donor_clip_index > len(donor_rows):
        raise ValueError("Donor must match PPQ and contain the chosen clip index")
    donor_at, _, donor_item, _, _, donor_group = donor_rows[donor_clip_index - 1]
    neutral_tail = donor_raw[donor_at + 14:donor_at + _STRIDE]
    if (donor_item <= _CHANNEL_LIMIT or donor_group
            or hashlib.sha256(neutral_tail).hexdigest() != _NEUTRAL_TAIL_SHA256
            or not _notes_by_pattern(donor_raw, donor_channels).get(
                donor_item - _CHANNEL_LIMIT, (0, 0)
            )[0]):
        raise ValueError("Choose a native neutral, untrimmed Pattern Clip with notes as donor")

    notes = _notes_by_pattern(raw, channels)
    occupied = [(t, t + span, track) for _, t, _, span, track, _ in rows]
    placed = {item - _CHANNEL_LIMIT for _, _, item, _, _, _ in rows if item > _CHANNEL_LIMIT}
    wanted, entries = [], []
    for row in placements:
        if (any(type(v) is not int for v in (row.pattern, row.bar, row.bars, row.track))
                or not (1 <= row.pattern <= 999 and 1 <= row.bar <= 999
                        and 1 <= row.bars <= 128 and 1 <= row.track <= 500)):
            raise ValueError("Use bounded positive integer pattern, start bar, length and track")
        count, last = notes.get(row.pattern, (0, 0))
        t, span = (row.bar - 1) * 4 * ppq, row.bars * 4 * ppq
        if row.pattern in placed or not count or last > span:
            raise ValueError("Pattern must be unplaced, populated, and fit the complete note span")
        if any(track == row.track and t < hi and lo < t + span for lo, hi, track in occupied):
            raise ValueError("A requested placement overlaps another clip on its track")
        placed.add(row.pattern)
        occupied.append((t, t + span, row.track))
        item = _CHANNEL_LIMIT + row.pattern
        clip = struct.pack("<IHHIH", t, _CHANNEL_LIMIT, item, span, 500 - row.track) + neutral_tail
        wanted.append((clip, (t, item, span, row.track, 0)))
        entries.append({"pattern": row.pattern, "track": row.track, "start_bar": row.bar,
                        "bars": row.bars, "start_tick": t, "length_ticks": span,
                        "notes": count, "last_note_end_tick": last})

    receipt = {"source_sha256": hashlib.sha256(raw).hexdigest(),
               "donor_sha256": hashlib.sha256(donor_raw).hexdigest(),
               "donor_clip_index": donor_clip_index, "ppq": ppq,
               "placements": entries, "native_reopen_verified": False}
    token = _signature(receipt)
    if output is None:
        return {"status": "preview", "preview_token": token, **receipt}
    if preview_token != token:
        raise ValueError("Missing or stale placement preview")
    [(start, offset, end)] = [(s, o, e) for key, s, o, e in _event_positions(raw) if key == 233]
    payload = raw[offset:end] + b"".join(c for c, _ in wanted)
    updated = raw[:start] + _variable(233, payload) + raw[end:]
    if len(updated) > _BYTE_LIMIT:
        raise ValueError("Updated project exceeds supported size")
    updated = updated[:18] + struct.pack("<I", len(updated) - 22) + updated[22:]
    new_ppq, new_channels, new_rows = _parse(updated, inspect_initial_meter=True)
    [(new_start, _, new_end)] = [(s, o, e) for key, s, o, e in _event_positions(updated) if key == 233]
    observed_rows = [x[1:] for x in new_rows]
    target_rows = [x[1:] for x in rows] + [r for _, r in wanted]
    if (new_ppq != ppq or new_channels != channels or observed_rows != target_rows
            or updated[22:new_start] != raw[22:start] or updated[new_end:] != raw[end:]):
        raise RuntimeError("Saved Playlist copy failed exact readback")
    if _read_project(str(donor)) != (donor, donor_raw):
        raise ValueError("Donor changed before writing the project copy")
    dest = _publish_verified(source, raw, updated, output, [])
    return {"status": "saved_copy_verified", "output": dest,
            "output_sha256": hashlib.sha256(updated).hexdigest(), **receipt}
