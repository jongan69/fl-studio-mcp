"""Insert one default Audio Clip into an FL 26.1.7 saved sibling copy."""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path

from fl_studio_mcp.tools.clip_fidelity import verify_neutral_clip_render
from fl_studio_mcp.tools.playlist import (
    _BYTE_LIMIT,
    _events,
    _parse,
    _pcm_wav,
    _publish_relink,
    _read_project,
    _sample_event,
)
from fl_studio_mcp.tools.stem_separation import _sha256 as _digest_file

_CHANNEL_EVENTS = (
    64,
    21,
    201,
    212,
    203,
    155,
    128,
    41,
    0,
    209,
    138,
    139,
    89,
    97,
    48,
    69,
    86,
    71,
    83,
    74,
    75,
    76,
    85,
    131,
    70,
    104,
    50,
    219,
    229,
    221,
    215,
    132,
    144,
    145,
    32,
    228,
    228,
    218,
    218,
    218,
    218,
    218,
    143,
    20,
    196,
    170,
    51,
)


def _event_positions(raw):
    start = 22
    for key, offset, size in _events(raw):
        end = offset + size
        yield key, start, offset, end
        start = end


def _variable(key: int, payload: bytes) -> bytes:
    encoded = _sample_event(payload)  # All short FL variable events use the same length format.
    return bytes([key]) + encoded[1:]


def _declared_tempo(raw: bytes) -> int:
    tempos = []
    head = True
    for key, _, off, end in _event_positions(raw):
        if key in (64, 65, 99, 233, 236):
            head = False
        if key == 156 and head:
            tempos.append(int.from_bytes(raw[off:end], "little"))
        if key in (223, 234) and end != off:
            raise ValueError("Projects with recorded controllers or automation are unsupported")
        if key == 21 and raw[off:end] == b"\x05":
            raise ValueError("Projects with automation channels are unsupported")
    if len(tempos) != 1 or not 40000 <= tempos[0] <= 240000:
        raise ValueError("Expected one 40–240 BPM project tempo in the native header")
    return tempos[0]


def _clip_ticks(audio: dict, ppq: int, tempo: int) -> tuple[int, int]:
    numerator = audio["frames"] * ppq * tempo
    denominator = audio["sample_rate"] * 60_000
    floor = numerator // denominator
    ceil = (numerator + denominator - 1) // denominator
    return floor, ceil


def _donor_control_block(raw: bytes, item: int):
    events = list(_event_positions(raw))
    starts = [
        i
        for i, (k, _, o, e) in enumerate(events)
        if k == 64 and int.from_bytes(raw[o:e], "little") == item
    ]
    if len(starts) != 1:
        raise ValueError("Donor Audio Clip channel anchor is ambiguous")
    first = starts[0]
    block = events[first : first + len(_CHANNEL_EVENTS)]
    if tuple(row[0] for row in block) != _CHANNEL_EVENTS:
        raise ValueError("Donor does not have the supported native Audio Clip event layout")
    return block


def _safe_sample(link: bytes, relative_to: Path) -> Path:
    path = link.decode("utf-16le")
    if (
        not path.endswith("\0")
        or not path[:-1]
        or "\0" in path[:-1]
        or path.startswith("%")
        or "\\" in path
    ):
        raise ValueError("Use an ordinary local PCM WAV link in the donor")
    resolved = (relative_to / path[:-1]).resolve(strict=True)
    if resolved.suffix.casefold() != ".wav" or not resolved.is_file():
        raise ValueError("Donor must reference a readable local PCM WAV file")
    return resolved


def _patched_donor_channel(
    donor: bytes,
    block,
    channel: int,
    sample_path: bytes,
    name: bytes,
) -> bytes:
    chunks = []
    for key, start, off, end in block:
        # Inline FL data remains private; one native local donor supplies its defaults.
        if key == 64:
            chunks.append(bytes([64]) + struct.pack("<H", channel))
        elif key == 203:
            chunks.append(_variable(203, name))
        elif key == 196:
            chunks.append(_variable(196, sample_path))
        else:
            chunks.append(donor[start:end])
    return b"".join(chunks)


def _plan_audio_clip(
    source: Path, raw: bytes, donor_project: str, wav: str, target_bar: int, track: int,
    donor_render: str,
):
    """Build and reparse one in-memory insert; return dependency checks for publication."""
    if type(target_bar) is not int or not 1 <= target_bar <= 999:
        raise ValueError("Use a whole target bar from 1 to 999")
    if type(track) is not int or not 1 <= track <= 500:
        raise ValueError("Use a Playlist track from 1 to 500")
    donor_path, donor = _read_project(donor_project)
    if source.samefile(donor_path):
        raise ValueError("Provide a separate native-saved scratch donor")
    ppq, channels, rows = _parse(raw)
    donor_ppq, donor_channels, donor_rows = _parse(donor)
    tempo, donor_tempo = _declared_tempo(raw), _declared_tempo(donor)
    if (ppq, tempo) != (donor_ppq, donor_tempo):
        raise ValueError("Donor and target must use the same PPQ and project tempo")
    if len(donor_rows) != 1:
        raise ValueError("Donor must have one untouched Audio Clip and no other Playlist items")
    off, donor_tick, donor_item, donor_len, _, donor_group = donor_rows[0]
    if (
        donor_tick != 0
        or donor_group
        or len([c for c in donor_channels.values() if c.get(21) == b"\x04"]) != 1
    ):
        raise ValueError("Donor must have one Audio Clip at bar 1, ungrouped")
    donor_info = donor_channels.get(donor_item, {})
    if donor_info.get(21) != b"\x04" or not donor_info.get(196):
        raise ValueError("Donor clip must have a linked PCM WAV")
    sample = Path(wav).expanduser().resolve(strict=True)
    if sample.suffix.casefold() != ".wav" or not sample.is_file():
        raise ValueError("Provide a readable local PCM WAV")
    donor_sample = _safe_sample(donor_info[196], donor_path.parent)
    audio, donor_audio = _pcm_wav(sample), _pcm_wav(donor_sample)
    geometry = ("sample_rate", "channels", "channel_mask", "frames", "bits_per_sample")
    if any(audio[key] != donor_audio[key] for key in geometry):
        raise ValueError("Replacement and donor WAV geometry must match exactly")
    donor_lengths = _clip_ticks(donor_audio, donor_ppq, donor_tempo)
    if donor_len not in donor_lengths:
        raise ValueError("Donor clip length is not a native whole-source length")
    # Reuse the native length rather than guessing its fractional-tick rounding.
    # This also keeps donor channel data consistent with the replacement geometry.
    clip_length = donor_len
    position = (target_bar - 1) * ppq * 4
    if any(
        t == track and s < position + clip_length and position < s + n for _, s, _, n, t, _ in rows
    ):
        raise ValueError("Target would overlap an existing clip on the same track")
    if sorted(r[1] for r in rows) != [r[1] for r in rows]:
        raise ValueError("Re-save the project in FL to verify the native Playlist row order")
    if list(channels) != list(range(len(channels))) or not 0 <= len(channels) < 1000:
        raise ValueError("Target needs contiguous channel IDs and fewer than 1000 channels")
    channel = len(channels)
    block = _donor_control_block(donor, donor_item)
    native_row = donor[off : off + 88]
    # Untouched audio placements have no grouping or clip trim offsets.
    if struct.unpack_from("<ff", native_row, 24) != (-1.0, -1.0) or native_row[
        16:24
    ] != bytes.fromhex("7800408040648080"):
        raise ValueError("Donor offsets are trimmed or use an unsupported arrangement format")
    static_fields = {104: b"\0\0", 201: b"\0\0", 143: b"\x02\x01\0\0"}
    if any(donor[o:e] != static_fields[key] for key, _, o, e in block if key in static_fields):
        raise ValueError("Donor must use the default Audio Clip plugin and Master route")
    neutral = verify_neutral_clip_render(
        str(donor_sample), donor_render, 0.0, native_declick_tail_ms=12,
    )
    if not neutral["technical_pass"]:
        raise ValueError("Donor bounce failed neutral waveform verification")
    row_ids = [struct.unpack_from("<I", raw, r[0] + 32)[0] for r in rows]
    if len(set(row_ids)) != len(row_ids) or max(row_ids, default=0) >= 2**31 - 1:
        raise ValueError("Target Playlist row IDs are shared or unsupported")
    row_id = max(row_ids, default=0) + 1
    new_row = bytearray(native_row)
    struct.pack_into("<IHHIHH", new_row, 0, position, 20480, channel, clip_length, 500 - track, 0)
    struct.pack_into("<I", new_row, 32, row_id)
    sample_link = (str(sample) + "\0").encode("utf-16le")
    name = (sample.stem + "\0").encode("utf-16le")
    if len(sample_link) > 8192 or len(name) > 256:
        raise ValueError("Source WAV name or path is too long")
    new_channel = _patched_donor_channel(donor, block, channel, sample_link, name)
    events = list(_event_positions(raw))
    arrangements = [s for k, s, _, _ in events if k == 99]
    placement_events = [(s, o, e) for k, s, o, e in events if k == 233]
    if len(arrangements) != 1 or len(placement_events) != 1:
        raise ValueError("Use a native project with one supported Playlist arrangement")
    arrangement = arrangements[0]
    p_start, p_payload, p_end = placement_events[0]
    if p_start < arrangement or any(
        start >= arrangement for key, start, _, _ in events if key == 64
    ):
        raise ValueError("Unsupported ordering of channels and Playlist events")
    next_after = sum(s <= position for _, s, *_ in rows)
    at = p_payload + 88 * next_after
    payload = raw[p_payload:at] + new_row + raw[at:p_end]
    body = (
        raw[22:arrangement]
        + new_channel
        + raw[arrangement:p_start]
        + _variable(233, payload)
        + raw[p_end:]
    )
    if len(body) + 22 > _BYTE_LIMIT:
        raise ValueError("Result would exceed the project size limit")
    updated = raw[:10] + struct.pack("<H", len(channels) + 1) + raw[12:18]
    updated += struct.pack("<I", len(body)) + body
    got_ppq, got_channels, got_rows = _parse(updated)
    want_rows = [r[1:] for r in rows]
    want_rows.insert(next_after, (position, channel, clip_length, track, 0))
    if (
        (got_ppq, got_channels) != (ppq, {**channels, channel: {21: b"\x04", 196: sample_link}})
        or [r[1:] for r in got_rows] != want_rows
        or _declared_tempo(updated) != tempo
    ):
        raise RuntimeError("FLP reparse did not verify the new clip and original arrangement")
    new_block = _donor_control_block(updated, channel)
    new_arranged = list(_event_positions(updated))
    new_p_start, new_p_end = next((s, e) for k, s, _, e in new_arranged if k == 233)
    new_channel_start, new_channel_end = new_block[0][1], new_block[-1][3]
    if (
        updated[22:new_channel_start] != raw[22:arrangement]
        or updated[new_channel_start:new_channel_end] != new_channel
        or updated[new_channel_end:new_p_start] != raw[arrangement:p_start]
        or updated[new_p_end:] != raw[p_end:]
    ):
        raise RuntimeError("FLP event readback changed non-target bytes")
    new_off = got_rows[next_after][0]
    if updated[new_off : new_off + 88] != new_row or any(
        updated[r_new[0] : r_new[0] + 88] != raw[r_old[0] : r_old[0] + 88]
        for r_old, r_new in zip(rows, got_rows[:next_after] + got_rows[next_after + 1 :])
    ):
        raise RuntimeError("FLP row readback changed non-target bytes")
    receipt = {
        "source": str(source),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "donor": str(donor_path),
        "donor_sha256": hashlib.sha256(donor).hexdigest(),
        "donor_wav": {**donor_audio, "path": str(donor_sample)},
        "donor_render_proof": neutral,
        "sample": {**audio, "path": str(sample)},
        "target_bar": target_bar,
        "track": track,
        "new_channel": channel,
        "position_ticks": position,
        "length_ticks": clip_length,
        "native_reopen_verified": False,
    }
    def check_dependencies():
        if (
            _read_project(donor_project) != (donor_path, donor)
            or Path(wav).expanduser().resolve(strict=True) != sample
            or _safe_sample(donor_info[196], donor_path.parent) != donor_sample
            or _pcm_wav(sample) != audio
            or _pcm_wav(donor_sample) != donor_audio
            or _digest_file(Path(donor_render).expanduser().resolve(strict=True))
            != neutral["render_sha256"]
        ):
            raise ValueError("Project or WAV changed during verification")

    return updated, receipt, check_dependencies


def _signature(receipt: dict) -> str:
    return hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _publish_verified(source, raw, updated, output, check_dependencies):
    dest = Path(output).expanduser().absolute()
    if dest.parent.resolve(strict=True) != source.parent or dest.suffix.lower() != ".flp":
        raise ValueError("Choose a new sibling FLP so existing relative media links stay intact")
    for check in check_dependencies:
        check()
    if _read_project(str(source)) != (source, raw):
        raise ValueError("Project or WAV changed during verification")
    _publish_relink(dest, updated)
    return str(dest)


def insert_saved_audio_clip(
    project: str,
    donor_project: str,
    wav: str,
    target_bar: int,
    track: int,
    donor_render: str,
    output: str | None = None,
    expected_preview_sha256: str | None = None,
) -> dict:
    """Insert a new FL audio channel and full WAV via a native-saved scratch donor.

    For supported FL 26.1.7.5421 fixed-4/4 project copies only. Donor must be
    a native-saved scratch project with one default, full, unedited audio clip.
    Preview verifies the supplied isolated donor bounce and binds its digest
    along with both projects, both audio files, bar and track. Apply requires
    that exact preview receipt and a new sibling FLP. Does not open or save FL.
    """
    source, raw = _read_project(project)
    updated, receipt, check = _plan_audio_clip(
        source, raw, donor_project, wav, target_bar, track, donor_render,
    )
    signature = _signature(receipt)
    receipt["preview_sha256"] = signature
    if output is None:
        return {"status": "preview", **receipt}
    if expected_preview_sha256 != signature:
        raise ValueError("Preview is missing or stale; source and output were not modified")
    dest = _publish_verified(source, raw, updated, output, [check])
    return {
        "status": "saved_copy_verified",
        "output": dest,
        "output_sha256": hashlib.sha256(updated).hexdigest(),
        **receipt,
    }


@dataclass(frozen=True)
class AudioPlacement:
    wav: str
    donor_project: str
    donor_render: str
    target_bar: int
    track: int


def insert_saved_audio_clips(
    project: str,
    placements: list[AudioPlacement],
    output: str | None = None,
    expected_preview_sha256: str | None = None,
) -> dict:
    """Preview 2–8 donor-verified WAV placements and publish a single sibling FLP.

    For supported FL Studio 26.1.7.5421 projects only. Each WAV needs an exact
    geometry donor and neutral render, same tempo/PPQ, and no same-track
    overlap. Preview binds the ordered edits, inputs and final bytes. No
    intermediate project is written; on any error there is no partial batch.
    """
    if not 2 <= len(placements) <= 8:
        raise ValueError("Batch requires 2–8 ordered audio placements")
    source, raw = _read_project(project)
    updated = raw
    clips, checks = [], []
    for i, row in enumerate(placements, 1):
        try:
            updated, receipt, check = _plan_audio_clip(
                source, updated, row.donor_project, row.wav, row.target_bar, row.track,
                row.donor_render,
            )
        except (ValueError, OSError) as exc:
            raise ValueError(f"Placement {i}: {exc}") from exc
        clips.append({k: v for k, v in receipt.items()
                      if k not in {"source", "source_sha256", "native_reopen_verified"}})
        checks.append(check)
    result = {
        "source": str(source),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "planned_output_sha256": hashlib.sha256(updated).hexdigest(),
        "clips": clips,
        "native_reopen_verified": False,
    }
    signature = _signature(result)
    result["preview_sha256"] = signature
    if output is None:
        return {"status": "preview", **result}
    if expected_preview_sha256 != signature:
        raise ValueError("Batch preview is missing or stale; source and output were not modified")
    dest = _publish_verified(source, raw, updated, output, checks)
    return {"status": "saved_copy_verified", "output": dest, **result}
