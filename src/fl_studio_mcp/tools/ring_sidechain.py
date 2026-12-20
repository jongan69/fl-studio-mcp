"""Select the external input in the qualified, pre-routed Frequency Shifter template."""

from __future__ import annotations

import hashlib
from pathlib import Path

from fl_studio_mcp.tools.audio_insert import (
    _event_positions, _publish_verified, _safe_sample, _signature, _variable,
)
from fl_studio_mcp.tools.playlist import _parse, _pcm_wav, _read_project
from fl_studio_mcp.tools.stem_separation import _sha256

_NAME = "Frequency Shifter\0".encode("utf-16le")
_LAYOUT_SHA256 = "825507bf53119d5384af152e6f79f29cbb76f8c6d76eab76897f9cd6b63a71a2"


def _inspect(raw: bytes) -> tuple[int, int]:
    ppq, channels, rows = _parse(raw)
    if ppq != 96 or list(channels) != [0, 1, 2] or [r[1:] for r in rows] != [
        (0, 1, 384, 1, 0), (0, 2, 384, 2, 0),
    ] or [channels[c].get(21) for c in channels] != [b"\0", b"\4", b"\4"]:
        raise ValueError("Use the qualified two-source Frequency Shifter scratch template")
    events = list(_event_positions(raw))
    matches = [
        i for i, (k, _, o, e) in enumerate(events)
        if k == 201 and raw[o:e] == _NAME
    ]
    if len(matches) != 1:
        raise ValueError("Expected exactly one Frequency Shifter")
    i = matches[0]
    context = events[i - 1:i + 6]
    if [k for k, *_ in context] != [236, 201, 212, 155, 128, 41, 213]:
        raise ValueError("Frequency Shifter wrapper order changed")
    _, _, o, e = context[-1]
    if e - o != 52 or raw[e - 4:e] not in (b"\0" * 4, b"\1\0\0\0"):
        raise ValueError("Frequency Shifter selector state is unsupported")
    canonical = []
    nlinks = 0
    for k, start, payload, end in events:
        if k == 196:
            canonical.append(_variable(k, b"\0\0"))
            nlinks += 1
        elif payload == o:
            canonical.append(raw[start:e - 4] + b"\0" * 4)
        else:
            canonical.append(raw[start:end])
    if nlinks != 2 or hashlib.sha256(b"".join(canonical)).hexdigest() != _LAYOUT_SHA256:
        raise ValueError("The stock plugin, mixer topology or verified routing changed")
    return e - 4, raw[e - 4]


def _clips(source: Path, raw: bytes) -> list[dict]:
    _, channels, _ = _parse(raw)
    seen = []
    for c in (1, 2):
        p = _safe_sample(channels[c][196], source.parent)
        detail = _pcm_wav(p)
        if (detail["sample_rate"], detail["channels"], detail["frames"],
                detail["bits_per_sample"]) != (44100, 2, 88200, 16):
            raise ValueError("Keep both source WAVs exactly two seconds, stereo PCM16 at 44.1 kHz")
        seen.append({"channel": c, "sha256": _sha256(p)})
    return seen


def select_saved_ring_sidechain(
    project: str,
    output: str | None = None,
    preview_token: str | None = None,
) -> dict:
    """Select native sidechain input 1 in a new sibling of the known template.

    The existing Insert 3 sidechain into Insert 2 must have been created
    manually and verified. This edits the selector only: no route is created,
    no plugin is loaded, and no active or source project is changed.
    """
    src, raw = _read_project(project)
    offset, active = _inspect(raw)
    if active:
        raise ValueError("The verified sidechain is already selected")
    result = {"source_sha256": hashlib.sha256(raw).hexdigest(),
              "sources": _clips(src, raw), "sidechain_source_track": 3,
              "effect_track": 2, "old_selector": 0, "new_selector": 1,
              "native_reopen_verified": False}
    token = _signature(result)
    if output is None:
        return {"status": "preview", "preview_token": token, **result}
    if token != preview_token:
        raise ValueError("Sidechain selection preview is missing or stale")
    new = raw[:offset] + b"\1" + raw[offset + 1:]
    if _inspect(new) != (offset, 1):
        raise RuntimeError("Saved selector did not read back")
    def validate_media():
        if _clips(src, raw) != result["sources"]:
            raise ValueError("Sidechain source audio changed")

    dest = _publish_verified(src, raw, new, output, [validate_media])
    return {"status": "saved_copy_verified", "output": dest,
            "output_sha256": hashlib.sha256(new).hexdigest(), **result}
