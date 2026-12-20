"""Narrow saved-copy Playlist adapter for FL Studio 26.1.7 (88-byte clips)."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import struct
import tempfile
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


def _parse(raw: bytes, *, inspect_initial_meter: bool = False):
    _, form, header_channels, ppq = struct.unpack_from("<IHHH", raw, 4)
    if form != 0 or not 24 <= ppq <= 960:
        raise ValueError("Unsupported FLP format or PPQ")
    versions, arrangement_starts, playlist = [], [], []
    header, channels, channel = {}, {}, None
    pending_meter_fields = ()
    initial_meter_seen = False
    for key, pos, size in _events(raw):
        data = raw[pos : pos + size]
        if pending_meter_fields:
            expected, *remaining = pending_meter_fields
            if key != expected or data != b"\x04":
                raise ValueError("Unsupported or incomplete initial 4/4 marker")
            pending_meter_fields = tuple(remaining)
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
            if (not inspect_initial_meter or initial_meter_seen or data != b"\0\0\0\x08"
                    or header.get(17) != 4 or header.get(18) != 4
                    or not header.get("closed") or arrangement_starts):
                raise ValueError("Unsupported time-signature marker")
            initial_meter_seen = True
            pending_meter_fields = (33, 34)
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
    if pending_meter_fields:
        raise ValueError("Incomplete initial 4/4 marker")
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


def _unplaced_pattern_ids(raw: bytes, rows: list) -> list[int]:
    populated = set()
    pattern = None
    for key, pos, size in _events(raw):
        if key in (64, 99, 233, 236):
            pattern = None
        if key == 65:
            pattern = int.from_bytes(raw[pos:pos + size], "little")
        if key == 224 and size and pattern:
            populated.add(pattern)
    placed = {item - _CHANNEL_LIMIT for _, _, item, _, _, _ in rows if item > _CHANNEL_LIMIT}
    return sorted(populated - placed)


def inspect_saved_playlist(project: str, offset: int = 0, limit: int = 64) -> dict:
    """Read clip positions and flag unplaced populated patterns in a supported saved FLP."""
    if type(offset) is not int or not 0 <= offset <= 10000 or not 1 <= limit <= 128:
        raise ValueError("Use an offset of 0–10000 and limit of 1–128")
    _, raw = _read_project(project)
    ppq, channels, rows = _parse(raw, inspect_initial_meter=True)
    page = []
    for index, (_, start, item, length, track, group) in enumerate(
        rows[offset : offset + limit], offset + 1
    ):
        channel = channels.get(item, {})
        sample = channel.get(196, b"")
        audio = channel.get(21) == b"\x04"
        if audio:
            kind = "audio"
        elif channel.get(21) == b"\x05":
            kind = "automation"
        else:
            kind = "pattern" if item > _CHANNEL_LIMIT else "channel"
        page.append(
            {
                "clip_index": index,
                "position_ticks": start,
                "length_ticks": length,
                "start_bar": 1 + start / (ppq * 4),
                "track": track,
                "grouped": bool(group),
                "kind": kind,
                "item_id": item - _CHANNEL_LIMIT if item > _CHANNEL_LIMIT else item,
                "sample": sample.decode("utf-16le", errors="replace").rstrip("\0")
                if audio
                else None,
            }
        )
    unplaced = _unplaced_pattern_ids(raw, rows)
    return {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "ppq": ppq,
        "unplaced_note_pattern_count": len(unplaced),
        "unplaced_note_pattern_ids": unplaced[:16],
        "clip_count": len(rows),
        "clips": page,
        "scope": "Saved Playlist only, not the pattern editor or live session. "
        "A MIDI import can create a populated pattern without placing any clip.",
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


def _pcm_wav(path: Path) -> dict:
    """Read standard integer PCM RIFF/WAVE geometry and hash the exact file."""
    with path.open("rb") as f:
        st = os.fstat(f.fileno())
        if not 44 <= st.st_size <= 1024**3:
            raise ValueError("PCM WAV must be between 44 bytes and 1 GiB")
        header = f.read(12)
        if (
            len(header) != 12
            or header[:4] != b"RIFF"
            or header[8:] != b"WAVE"
            or struct.unpack_from("<I", header, 4)[0] != st.st_size - 8
        ):
            raise ValueError("Expected a complete RIFF PCM WAV")
        fmt, size, channel_mask = None, None, None
        for _ in range(1024):
            if f.tell() == st.st_size:
                break
            chunk = f.read(8)
            if len(chunk) != 8:
                raise ValueError("Truncated WAV chunk header")
            tag, n = struct.unpack("<4sI", chunk)
            end = f.tell() + n + n % 2
            if end > st.st_size:
                raise ValueError("Truncated WAV chunk")
            if tag == b"fmt ":
                if fmt is not None or n < 16:
                    raise ValueError("Missing or ambiguous WAV format")
                fmt = struct.unpack("<HHIIHH", f.read(16))
                if fmt[0] == 0xFFFE:
                    if n < 40:
                        raise ValueError("Truncated WAVE_FORMAT_EXTENSIBLE")
                    extension, valid_bits, channel_mask = struct.unpack("<HHI", f.read(8))
                    subtype = f.read(16)
                    if (
                        extension != 22
                        or not 1 <= valid_bits <= fmt[5]
                        or subtype != bytes.fromhex("0100000000001000800000aa00389b71")
                        or (channel_mask and channel_mask.bit_count() != fmt[1])
                    ):
                        raise ValueError("Expected WAVE_FORMAT_EXTENSIBLE integer PCM")
                    fmt = (1, *fmt[1:])
            elif tag == b"data":
                if size is not None:
                    raise ValueError("Ambiguous WAV audio data")
                size = n
            f.seek(end)
        else:
            raise ValueError("Too many WAV chunks")
        if fmt is None or not size:
            raise ValueError("Missing PCM WAV format or audio")
        encoding, channels, rate, bytes_per_sec, block, bits = fmt
        if (
            encoding != 1
            or bits not in (8, 16, 24, 32)
            or not 1 <= channels <= 8
            or not 1 <= rate <= 384000
            or block != channels * (bits // 8)
            or bytes_per_sec != rate * block
            or size % block
        ):
            raise ValueError("Expected standard integer PCM WAV with complete sample frames")
        f.seek(0)
        digest = hashlib.sha256()
        size_read = 0
        while chunk := f.read(1024**2):
            size_read += len(chunk)
            if size_read > st.st_size:
                raise ValueError("WAV changed while reading")
            digest.update(chunk)
        end_stat = os.fstat(f.fileno())
        if size_read != st.st_size or (
            st.st_mtime_ns,
            st.st_ctime_ns,
        ) != (end_stat.st_mtime_ns, end_stat.st_ctime_ns):
            raise ValueError("WAV changed while reading")
    return {
        "sample_rate": rate,
        "channels": channels,
        "channel_mask": channel_mask or {1: 4, 2: 3}.get(channels),
        "frames": size // block,
        "bits_per_sample": bits,
        "sha256": digest.hexdigest(),
    }


def _link_event(raw: bytes, item: int) -> tuple[int, int, int]:
    """Return event-start, sample-start and sample-end for the target channel."""
    channel, prior_end = None, 22
    matches = []
    for key, pos, size in _events(raw):
        if key in (65, 99, 233, 236):
            channel = None
        if key == 64:
            channel = int.from_bytes(raw[pos : pos + size], "little")
        if key == 196 and channel == item:
            matches.append((prior_end, pos, pos + size))
        prior_end = pos + size
    if len(matches) != 1 or raw[matches[0][0]] != 196:
        raise ValueError("Could not isolate a unique native sample-link event")
    return matches[0]


def _sample_event(payload: bytes) -> bytes:
    n, size = len(payload), bytearray()
    while n >= 128:
        size.append((n & 127) | 128)
        n >>= 7
    size.append(n)
    return bytes([196]) + size + payload


def relink_audio_clip(
    project: str,
    clip_index: int,
    replacement: str,
    output: str | None = None,
    expected_preview_sha256: str | None = None,
) -> dict:
    """Preview or replace one unshared clip's PCM WAV link in a new sibling FLP.

    Exact frame count, channels and sample rate must match. No output means
    preview. Apply requires its receipt hash, which binds the saved project,
    clip index, original sample and replacement path/content. Only an absolute
    replacement link and its event/chunk lengths change; FL is not opened.
    """
    if type(clip_index) is not int or clip_index < 1:
        raise ValueError("Use a positive one-based clip index")
    source, raw = _read_project(project)
    ppq, channels, rows = _parse(raw)
    if clip_index > len(rows):
        raise ValueError("Clip index is beyond the saved arrangement")
    _, tick, item, span, track, group = rows[clip_index - 1]
    channel = channels.get(item, {})
    if channel.get(21) != b"\x04" or not channel.get(196) or group:
        raise ValueError("Choose an existing ungrouped native Audio Clip with a WAV link")
    if sum(row[2] == item for row in rows) != 1:
        raise ValueError("The audio channel is shared by more than one Playlist clip")
    link = channel[196].decode("utf-16le")
    if not link.endswith("\0") or not link[:-1] or "\0" in link[:-1]:
        raise ValueError("Expected one terminated native sample link")
    if link.startswith("%") or "\\" in link:
        raise ValueError("Use an ordinary local PCM WAV path, not an FL alias or foreign path")
    original = (source.parent / link[:-1]).resolve(strict=True)
    replacement_wav = Path(replacement).expanduser().resolve(strict=True)
    if any(p.suffix.casefold() != ".wav" or not p.is_file() for p in (original, replacement_wav)):
        raise ValueError("Both linked samples must be local, readable .wav files")
    if original.samefile(replacement_wav):
        raise ValueError("Replacement already refers to the linked sample")
    new_link = (str(replacement_wav) + "\0").encode("utf-16le")
    if len(new_link) > 8192:
        raise ValueError("Replacement sample link is too long")
    before, after = _pcm_wav(original), _pcm_wav(replacement_wav)
    shape = ("sample_rate", "channels", "channel_mask", "frames")
    if any(before[k] != after[k] for k in shape):
        raise ValueError(
            "Replacement must match sample rate, channels, layout and exact frame count"
        )
    start, payload_start, end = _link_event(raw, item)
    if raw[payload_start:end] != channel[196]:
        raise RuntimeError("Sample event offset does not match the verified channel")
    body = raw[22:start] + _sample_event(new_link) + raw[end:]
    if len(body) + 22 > _BYTE_LIMIT:
        raise ValueError("Result would exceed the saved FLP size limit")
    updated = raw[:18] + struct.pack("<I", len(body)) + body
    want_channels = {**channels, item: {**channel, 196: new_link}}
    actual_ppq, actual_channels, actual_rows = _parse(updated)
    if (
        (actual_ppq, actual_channels) != (ppq, want_channels)
        or [r[1:] for r in rows] != [r[1:] for r in actual_rows]
        or updated[:18] != raw[:18]
    ):
        raise RuntimeError("FLP reparse did not confirm the exact relink")
    new_start, new_payload, new_end = _link_event(updated, item)
    if (
        new_start != start
        or updated[22:new_start] != raw[22:start]
        or updated[new_end:] != raw[end:]
        or updated[new_payload:new_end] != new_link
    ):
        raise RuntimeError("Non-target bytes changed during relink")
    receipt = {
        "clip_index": clip_index,
        "channel": item,
        "track": track,
        "position_ticks": tick,
        "length_ticks": span,
        "source": str(source),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "original": {**before, "path": str(original)},
        "replacement": {**after, "path": str(replacement_wav)},
        "native_reopen_verified": False,
    }
    signature = hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    receipt["preview_sha256"] = signature
    if output is None:
        return {"status": "preview", **receipt}
    if expected_preview_sha256 != signature:
        raise ValueError("Preview is missing or stale; source and output were not modified")
    dest = Path(output).expanduser().absolute()
    if dest.parent.resolve(strict=True) != source.parent or dest.suffix.lower() != ".flp":
        raise ValueError("Choose a new sibling FLP so existing relative media links stay intact")
    if (
        _read_project(str(source))[1] != raw
        or (source.parent / link[:-1]).resolve(strict=True) != original
        or Path(replacement).expanduser().resolve(strict=True) != replacement_wav
        or any(
            _pcm_wav(path) != expected
            for path, expected in ((original, before), (replacement_wav, after))
        )
    ):
        raise ValueError("Source or samples changed during verification")
    _publish_relink(dest, updated)
    return {
        "status": "saved_copy_verified",
        "output": str(dest),
        "output_sha256": hashlib.sha256(updated).hexdigest(),
        **receipt,
    }


def _publish_relink(dest: Path, updated: bytes) -> None:
    # First stage a verified write. APFS can publish it without overwriting;
    # ExFAT uses exclusive creation and verifies readback before reporting.
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "relink.flp"
        with staged.open("xb") as f:
            f.write(updated)
            f.flush()
            os.fsync(f.fileno())
        if staged.read_bytes() != updated:
            raise RuntimeError("Staged FLP readback did not match verified bytes")
        try:
            os.link(staged, dest)
        except OSError as error:
            if error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM):
                raise
            with dest.open("xb") as f:
                try:
                    f.write(updated)
                    f.flush()
                    os.fsync(f.fileno())
                    if dest.read_bytes() != updated:
                        raise RuntimeError("Saved FLP readback did not match verified bytes")
                except BaseException:
                    dest.unlink(missing_ok=True)
                    raise
