"""Narrow saved-copy Playlist adapter for FL Studio 26.1.7 (88-byte clips)."""

from __future__ import annotations

import hashlib
import os
import struct
from pathlib import Path

from fl_studio_mcp.tools.remix import _flp

_VERSION = b"26.1.7.5421\0"
_STRIDE = 88
_CHANNEL_LIMIT = 20480
_BYTE_LIMIT = 32 * 1024 * 1024


def _events(raw: bytes):
    pos = 22
    while pos < len(raw):
        key = storage = raw[pos]
        pos += 1
        # FL 26 extended events carry a separate storage class after a 24-bit ID.
        if key == 172:
            if pos + 4 > len(raw):
                raise ValueError("Truncated FLP extended event")
            key = 256 + int.from_bytes(raw[pos : pos + 3], "little")
            storage = raw[pos + 3]
            pos += 4
        if storage < 192:
            size = 1 << (storage // 64)
        else:
            size = 0
            for shift in range(0, 35, 7):
                if pos >= len(raw):
                    raise ValueError("Truncated FLP event length")
                byte = raw[pos]
                pos += 1
                size |= (byte & 127) << shift
                if byte < 128:
                    break
            else:
                raise ValueError("Invalid FLP event length")
        if pos + size > len(raw):
            raise ValueError("Truncated FLP event")
        yield key, pos, size
        pos += size


def _parse(raw: bytes):
    _, form, header_channels, ppq = struct.unpack_from("<IHHH", raw, 4)
    if form != 0 or not 24 <= ppq <= 960:
        raise ValueError("Unsupported FLP format or PPQ")
    versions, arrangement_starts, playlist = [], [], []
    header, channels, channel = {}, {}, None
    for key, pos, size in _events(raw):
        data = raw[pos : pos + size]
        if key == 199:
            versions.append(data)
        if key in (64, 65, 99, 233, 236):
            header.setdefault("closed", True)
        if key in (17, 18) and "closed" not in header:
            if key in header:
                raise ValueError("Duplicate project time signature")
            header[key] = data[0]
        if key == 99:
            arrangement_starts.append(int.from_bytes(data, "little"))
        if key == 233:
            playlist.append((pos, size))
        if key == 148 and int.from_bytes(data, "little") >> 24 == 8:
            raise ValueError("Mid-song time signatures aren't supported")
        if key in (65, 99, 233, 236):
            channel = None
        if key == 64:
            channel = int.from_bytes(data, "little")
            if channel in channels:
                raise ValueError("Duplicate FLP channel ID")
            channels[channel] = {}
        if channel is not None and key in (21, 196):
            if key in channels[channel]:
                raise ValueError("Ambiguous audio channel metadata")
            channels[channel][key] = data
    if versions != [_VERSION]:
        raise ValueError("Only the verified FL Studio 26.1.7.5421 project layout is accepted")
    if header.get(17) != 4 or header.get(18) != 4:
        raise ValueError("Only fixed 4/4 projects are supported")
    if header_channels != len(channels):
        raise ValueError("Channel count doesn't match the FLP header")
    if arrangement_starts != [0] or len(playlist) != 1:
        raise ValueError("Expected one native Playlist arrangement with ID 0")
    pos, size = playlist[0]
    if size % _STRIDE or size // _STRIDE > 10000:
        raise ValueError("Unsupported Playlist row width or count")
    rows = []
    for offset in range(pos, pos + size, _STRIDE):
        start, base, item, length, reverse, group = struct.unpack_from("<IHHIHH", raw, offset)
        if base != _CHANNEL_LIMIT or reverse >= 500 or not length:
            raise ValueError("Invalid native clip record")
        if item < _CHANNEL_LIMIT and item not in channels:
            raise ValueError("Playlist channel reference is missing")
        rows.append((offset, start, item, length, 500 - reverse, group))
    return ppq, channels, rows


def _read_project(path: str) -> tuple[Path, bytes]:
    source = _flp(path)
    if source.stat().st_size > _BYTE_LIMIT:
        raise ValueError("Playlist adapter is limited to FLP files of at most 32 MiB")
    with source.open("rb") as file:
        raw = file.read(_BYTE_LIMIT + 1)
    if len(raw) > _BYTE_LIMIT or int.from_bytes(raw[18:22], "little") != len(raw) - 22:
        raise ValueError("Project changed while reading")
    return source, raw


def inspect_saved_playlist(project: str, offset: int = 0, limit: int = 64) -> dict:
    """Read a page of clip positions from a saved, supported FLP; does not open FL."""
    if type(offset) is not int or not 0 <= offset <= 10000 or not 1 <= limit <= 128:
        raise ValueError("Use an offset of 0–10000 and limit of 1–128")
    _, raw = _read_project(project)
    ppq, channels, rows = _parse(raw)
    page = []
    for index, (_, start, item, length, track, group) in enumerate(
        rows[offset : offset + limit], offset + 1
    ):
        channel = channels.get(item, {})
        sample = channel.get(196, b"")
        audio = channel.get(21) == b"\x04"
        page.append(
            {
                "clip_index": index,
                "position_ticks": start,
                "length_ticks": length,
                "start_bar": 1 + start / (ppq * 4),
                "track": track,
                "grouped": bool(group),
                "kind": "audio" if audio else ("pattern" if item > _CHANNEL_LIMIT else "channel"),
                "item_id": item - _CHANNEL_LIMIT if item > _CHANNEL_LIMIT else item,
                "sample": sample.decode("utf-16le", errors="replace").rstrip("\0")
                if audio
                else None,
            }
        )
    return {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "ppq": ppq,
        "clip_count": len(rows),
        "clips": page,
        "scope": "Saved FLP, not live session.",
        "next_offset": offset + limit if offset + limit < len(rows) else None,
    }


def move_audio_clip(
    project: str,
    clip_index: int,
    target_bar: int,
    output: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    """Preview or move one existing ungrouped Audio Clip to a bar in a new sibling FLP.

    No output path means preview. Apply requires the source hash from preview.
    Track, duration, sample path and non-target bytes are preserved. This does
    not import a new stem, save an open FL session, or verify a native reopen.
    """
    if type(clip_index) is not int or clip_index < 1 or type(target_bar) is not int:
        raise ValueError("Use positive, one-based clip index and bar numbers")
    if not 1 <= target_bar <= 999:
        raise ValueError("Bar must be 1–999")
    source, raw = _read_project(project)
    digest = hashlib.sha256(raw).hexdigest()
    if output is not None and expected_sha256 != digest:
        raise ValueError("Preview is missing or stale; source was not modified")
    ppq, channels, rows = _parse(raw)
    if clip_index > len(rows):
        raise ValueError("Clip index is beyond the saved arrangement")
    offset, old_start, item, length, track, group = rows[clip_index - 1]
    channel = channels.get(item, {})
    if channel.get(21) != b"\x04" or not channel.get(196) or group:
        raise ValueError("Choose an existing ungrouped native Audio Clip with a sample")
    if len(channel[196]) % 2:
        raise ValueError("Invalid sample link encoding")
    sample = channel[196].decode("utf-16le").rstrip("\0")
    if not sample or "\0" in sample:
        raise ValueError("Invalid sample link")
    new_start = (target_bar - 1) * 4 * ppq
    if any(
        lane == track and row != offset and start < new_start + length and new_start < start + span
        for row, start, _, span, lane, _ in rows
    ):
        raise ValueError("Target overlaps another Playlist clip on the same track")
    receipt = {
        "clip_index": clip_index,
        "channel": item,
        "track": track,
        "source_sha256": digest,
        "from_tick": old_start,
        "to_tick": new_start,
        "length_ticks": length,
        "sample": sample,
        "native_reopen_verified": False,
    }
    if output is None:
        return {"status": "preview", **receipt}
    if new_start == old_start:
        raise ValueError("Target is already at the requested bar")
    dest = Path(output).expanduser().absolute()
    if dest.parent.resolve(strict=True) != source.parent or dest.suffix.lower() != ".flp":
        raise ValueError("Choose a new sibling FLP so existing relative media links stay intact")
    updated = raw[:offset] + struct.pack("<I", new_start) + raw[offset + 4 :]
    verified_ppq, verified_channels, verified_rows = _parse(updated)
    wanted_rows = list(rows)
    wanted_rows[clip_index - 1] = (offset, new_start, item, length, track, group)
    if (verified_ppq, verified_channels, verified_rows) != (ppq, channels, wanted_rows):
        raise RuntimeError("FLP reparse did not confirm the exact change")
    if source.read_bytes() != raw:
        raise ValueError("Source changed during verification")
    with dest.open("xb") as file:
        try:
            file.write(updated)
            file.flush()
            os.fsync(file.fileno())
            if dest.read_bytes() != updated:
                raise RuntimeError("Saved-copy readback did not match verified bytes")
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
    return {
        "status": "saved_copy_verified",
        "output": str(dest),
        "output_sha256": hashlib.sha256(updated).hexdigest(),
        **receipt,
    }
