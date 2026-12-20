"""Bounded value edit to an already-linked native Playlist automation clip."""

from __future__ import annotations

import hashlib
import math
import struct
from pathlib import Path

from fl_studio_mcp.tools.playlist import _events, _parse, _publish_relink, _read_project

_POINT_START = 21
_POINT_STRIDE = 24
_SIMPLE_HEADER = bytes.fromhex("0100000040000000000400000003000000")


def _envelope(raw, channel_id):
    ppq, channels, rows = _parse(raw)
    matching_rows = [(off, start, ticks, lane, grouping) for off, start, item, ticks, lane, grouping in rows
                     if item == channel_id]
    if channels.get(channel_id, {}).get(21) != b"\x05" or len(matching_rows) != 1:
        raise ValueError("Choose an existing native automation channel with exactly one placement")
    row_offset, start_tick, span, lane, group = matching_rows[0]
    if group or struct.unpack_from("<ff", raw, row_offset + 24) != (-1.0, -1.0):
        raise ValueError("Grouped or trimmed automation clips are not supported")
    current = None
    envelopes, links = [], []
    for key, offset, size in _events(raw):
        if key == 227 and size == 20 and struct.unpack_from("<H", raw, offset + 2)[0] == channel_id:
            links.append(raw[offset:offset + size])
        if key == 64:
            current = int.from_bytes(raw[offset:offset + size], "little")
        if key in (65, 99, 233, 236):
            current = None
        if key == 234 and current == channel_id:
            envelopes.append((offset, size))
    if len(links) != 1:
        raise ValueError("Expected exactly one supported native controller link for this channel")
    if len(envelopes) != 1:
        raise ValueError("Expected exactly one native automation envelope on the channel")
    offset, size = envelopes[0]
    payload = raw[offset:offset + size]
    if (size != 181 or not payload.startswith(_SIMPLE_HEADER)
            or struct.unpack_from("<I", payload, 17)[0] != 2):
        raise ValueError("Only the verified native two-point envelope layout is supported")
    points = [
        struct.unpack_from("<ddf4s", payload, _POINT_START + n * _POINT_STRIDE)
        for n in range(2)
    ]
    (start, first, t0, shape0), (end, last, t1, shape1) = points
    if not (
        start == 0 and end == span / ppq and end > 0
        and 0 <= first <= 1 and 0 <= last <= 1
        and t0 == t1 == 0 and shape0 == b"\0" * 4 and shape1 == b"\0\0\0\x02"
    ):
        raise ValueError("Use an untrimmed, zero-tension, full-length two-point envelope")
    return offset, (start_tick, span, lane, group), first, last


def set_saved_automation_end(
    project: str,
    channel_id: int,
    final_value: float,
    output: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Preview or edit the final normalized point of one existing native linear envelope.

    Apply to a fresh sibling FLP with the preview's source hash. Preserves
    the first point, timing, native target link and every byte outside the
    endpoint value. No live changes, new clips, new links, or target inference.
    """
    if type(channel_id) is not int or not 0 <= channel_id < 20480:
        raise ValueError("Use a native automation channel ID")
    if (type(final_value) not in (int, float) or not 0 <= final_value <= 1
            or not math.isfinite(final_value)):
        raise ValueError("The final point must be a finite normalized value from 0 to 1")
    source, raw = _read_project(project)
    digest = hashlib.sha256(raw).hexdigest()
    if output is not None and expected_sha256 != digest:
        raise ValueError("Preview is missing or stale; source was not modified")
    offset, (start, span, lane, group), first, last = _envelope(raw, channel_id)
    receipt = {
        "source_sha256": digest, "channel_id": channel_id, "track": lane,
        "start_tick": start, "length_ticks": span, "first_value": first,
        "old_final_value": last, "new_final_value": final_value,
        "native_reopen_verified": False,
    }
    if output is None:
        return {"status": "preview", **receipt}
    if final_value == last:
        raise ValueError("The final point already has the requested value")
    dest = Path(output).expanduser().absolute()
    if dest.parent.resolve(strict=True) != source.parent or dest.suffix.lower() != ".flp":
        raise ValueError("Choose a new sibling FLP so existing relative media links stay intact")
    value_offset = offset + _POINT_START + _POINT_STRIDE + 8
    updated = raw[:value_offset] + struct.pack("<d", final_value) + raw[value_offset + 8:]
    if _envelope(updated, channel_id) != (offset, (start, span, lane, group), first, final_value):
        raise RuntimeError("Saved-copy reparse did not confirm the exact change")
    if source.read_bytes() != raw:
        raise ValueError("Source changed during verification")
    _publish_relink(dest, updated)
    if dest.read_bytes() != updated:
        raise RuntimeError("Saved-copy readback did not match the verified bytes")
    return {"status": "saved_copy_verified", "output": str(dest),
            "output_sha256": hashlib.sha256(updated).hexdigest(), **receipt}
