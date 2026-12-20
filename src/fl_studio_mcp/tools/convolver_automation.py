"""Attach an editable native wet ramp to one verified Convolver scratch target."""

from __future__ import annotations

import hashlib
import math
import struct

from fl_studio_mcp.tools.audio_insert import _event_positions, _publish_verified, _signature, _variable
from fl_studio_mcp.tools.automation import _envelope
from fl_studio_mcp.tools.convolver_link import _slot
from fl_studio_mcp.tools.playlist import _parse, _read_project

_WET_EVENT = 0x71008001
_DONOR_FADER_EVENT = 0x70801FC0
_DONOR_INVARIANT_SHA256 = "c2c6598c94726b9f2ef31618c5e23bbb13dbfc0a70ee084c7ab99bda2b0e8581"


def create_saved_convolver_wet_ramp(
    project: str,
    donor_project: str,
    donor_channel: int,
    initial_value: float = 0.72,
    final_value: float = 0,
    output: str | None = None,
    preview_token: str | None = None,
) -> dict:
    """Preview or create a one-bar native Convolver wet automation clip in a sibling FLP.

    Pinned to the native Insert 4 Slot 1 scratch target. The exact donor needs
    a linked one-bar two-point Insert 2 mixer-volume automation clip. Refuses
    existing target automation or a busy lane. No live project or generic binding.
    """
    if type(donor_channel) is not int or not 0 <= donor_channel < 1000:
        raise ValueError("Use an explicit native donor automation channel ID")
    if any(type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= 1
           for v in (initial_value, final_value)):
        raise ValueError("Use finite normalized values from 0 to 1")
    src, raw = _read_project(project)
    donor, donor_raw = _read_project(donor_project)
    ppq, channels, rows = _parse(raw)
    pq, _, donor_rows = _parse(donor_raw)
    if (ppq != 96 or pq != ppq or not channels or max(channels) >= 999
            or len(channels) > 32 or any(c.get(21) == b"\x05" for c in channels.values())):
        raise ValueError("Use the verified 96-PPQ scratch layout without existing automation")
    slot_start, _, _, _ = _slot(raw)
    es = list(_event_positions(raw))
    ds = list(_event_positions(donor_raw))
    slot_i = next(i for i, (_, s, _, _) in enumerate(es) if s == slot_start)
    _, _, wrapper, _ = es[slot_i - 4]
    if struct.unpack_from("<I", raw, wrapper)[0] != 4:
        raise ValueError("The verified native Convolver must be in Insert 4")
    offset, (at, length, lane, group), _, _ = _envelope(donor_raw, donor_channel)
    if at != 0 or length != 384 or group or lane != 4:
        raise ValueError("The verified donor is an untrimmed one-bar automation clip on track four")
    if any(track == lane and position < 384 for _, position, _, _, track, _ in rows):
        raise ValueError("The selected automation track is occupied in bar one")
    if any(key == 227 for key, _, _, _ in es):
        raise ValueError("Existing internal controller mappings are not supported")
    settings = [donor_raw[o:e] for key, _, o, e in ds if key == 227 and e - o == 20
                and int.from_bytes(donor_raw[o + 2:o + 4], "little") == donor_channel]
    if len(settings) != 1 or struct.unpack_from("<I", settings[0], 8)[0] != _DONOR_FADER_EVENT:
        raise ValueError("Use the native Insert 2 Volume automation donor")

    channel = max(channels) + 1
    first = next(i for i, (key, _, o, e) in enumerate(ds) if key == 64
                 and int.from_bytes(donor_raw[o:e], "little") == donor_channel)
    last = next(i for i, (key, _, _, _) in enumerate(ds[first + 1:], first + 1) if key in (64, 99))
    invariant = b"".join(donor_raw[s:e] for key, s, _, e in ds[first:last]
                         if key not in {64, 203, 234})
    if hashlib.sha256(invariant).hexdigest() != _DONOR_INVARIANT_SHA256:
        raise ValueError("Donor contains unqualified automation channel state")
    block = []
    required = {64, 203, 234}
    for key, s, o, e in ds[first:last]:
        if key in required:
            required.remove(key)
        elif key in (64, 203, 234):
            raise ValueError("Ambiguous donor automation channel")
        if key == 64:
            block.append(bytes([key]) + struct.pack("<H", channel))
        elif key == 203:
            block.append(_variable(key, "Convolver - Wet level\0".encode("utf-16le")))
        elif key == 234:
            if o != offset:
                raise ValueError("Donor has a conflicting automation envelope")
            envelope = bytearray(donor_raw[o:e])
            struct.pack_into("<d", envelope, 29, initial_value)
            struct.pack_into("<d", envelope, 53, final_value)
            block.append(_variable(key, bytes(envelope)))
        else:
            block.append(donor_raw[s:e])
    if required:
        raise ValueError("Incomplete native automation channel block")
    link = bytearray(settings[0])
    struct.pack_into("<H", link, 2, channel)
    struct.pack_into("<I", link, 8, _WET_EVENT)
    row = bytearray(next(donor_raw[o:o+88] for o, _, item, _, _, _ in donor_rows
                         if item == donor_channel))
    struct.pack_into("<H", row, 6, channel)
    first_channel = next(s for key, s, _, _ in es if key == 64)
    arrangement = next(s for key, s, _, _ in es if key == 99)
    _, start, data, end = next(x for x in es if x[0] == 233)
    updated = (raw[:first_channel] + _variable(227, bytes(link)) + raw[first_channel:arrangement]
               + b"".join(block) + raw[arrangement:start] + _variable(233, raw[data:end] + row)
               + raw[end:])
    updated = (updated[:10] + struct.pack("<H", len(channels) + 1) + updated[12:18]
               + struct.pack("<I", len(updated) - 22) + updated[22:])
    _, mapped, arranged = _parse(updated)
    _, where, first_value, last_value = _envelope(updated, channel)
    if (where != (0, 384, lane, 0) or tuple(map(float, (initial_value, final_value))) != (
            first_value, last_value) or
            {k: v for k, v in mapped.items() if k != channel} != channels or
            [r[1:] for r in arranged[:-1]] != [r[1:] for r in rows]):
        raise RuntimeError("Native automation copy failed exact project readback")

    result = {"source_sha256": hashlib.sha256(raw).hexdigest(),
              "donor_sha256": hashlib.sha256(donor_raw).hexdigest(),
              "donor_channel": donor_channel, "channel": channel,
              "event_id": _WET_EVENT, "track": lane, "start_bar": 1, "bars": 1,
              "first_value": initial_value, "last_value": final_value,
              "native_reopen_verified": False}
    token = _signature(result)
    if output is None:
        return {"status": "preview", "preview_token": token, **result}
    if preview_token != token:
        raise ValueError("Wet automation preview is missing or stale")
    if _read_project(str(donor)) != (donor, donor_raw):
        raise ValueError("Automation donor changed before apply")
    dest = _publish_verified(src, raw, updated, output, [])
    return {"status": "saved_copy_verified", "output": dest,
            "output_sha256": hashlib.sha256(updated).hexdigest(), **result}
