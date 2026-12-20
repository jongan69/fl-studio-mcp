"""Verify an isolated wet return against a dry-only and three native split WAVs."""

from __future__ import annotations

import math
from contextlib import ExitStack
from pathlib import Path

from fl_studio_mcp.tools.stem_separation import _pcm, _samples, _sha256


def _dbfs(peak: int) -> float | None:
    return round(20 * math.log10(peak / 32768), 3) if peak else None


def verify_parallel_return(
    dry_baseline: str,
    dry_split: str,
    wet_split: str,
    master_split: str,
    active_frames: int,
    tail_start_frame: int,
) -> dict:
    """Check scratch split PCM16 WAVs: unchanged dry, isolated wet tail, summed master.

    Outputs must have a common start and no master processing. The baseline is
    a separate dry-only bounce and need only cover the supplied active frames.
    Uses strict scratch thresholds; not a general mix or impulse-response test.
    """
    if (
        type(active_frames) is not int or type(tail_start_frame) is not int
        or not 1 <= active_frames <= tail_start_frame
    ):
        raise ValueError("Provide positive active frames and a later or equal tail start frame")
    paths = [Path(p).expanduser().resolve(strict=True)
             for p in (dry_baseline, dry_split, wet_split, master_split)]
    if len(set(paths)) != len(paths):
        raise ValueError("Use four separate recordings")
    with ExitStack() as stack:
        source, dry, wet, master = [stack.enter_context(_pcm(p)) for p in paths]
        digests = [_sha256(p) for p in paths]
        frames = dry.getnframes()
        channels = dry.getnchannels()
        if (
            any(w.getnframes() != frames for w in (wet, master))
            or any(w.getnchannels() != channels for w in (source, wet, master))
            or source.getnframes() < active_frames or not tail_start_frame < frames
        ):
            raise ValueError("Use matching split geometry and a real tail window in the bounce")
        dry_error = sum_error = dry_peak = wet_peak = master_peak = dry_tail = wet_tail = 0
        active_peak = 0
        for at in range(0, frames, 65536):
            count = min(65536, frames - at)
            a, b, c = [_samples(w.readframes(count)) for w in (dry, wet, master)]
            if not len(a) == len(b) == len(c) == channels * count:
                raise ValueError("Split WAV data is incomplete")
            residual = max(abs(x + y - z) for x, y, z in zip(a, b, c, strict=True))
            sum_error = max(sum_error, residual)
            dry_peak = max(dry_peak, max(map(abs, a)))
            wet_peak = max(wet_peak, max(map(abs, b)))
            master_peak = max(master_peak, max(map(abs, c)))
            active = max(0, min(count, active_frames - at))
            if active:
                ref = _samples(source.readframes(active))
                active_peak = max(active_peak, max(map(abs, ref), default=0))
                dry_error = max(dry_error, max(abs(x - y) for x, y in zip(
                    ref, a[:active * channels], strict=True,
                )))
            tail = max(0, tail_start_frame - at) * channels
            dry_tail = max(dry_tail, max(map(abs, a[tail:]), default=0))
            wet_tail = max(wet_tail, max(map(abs, b[tail:]), default=0))
    if [_sha256(p) for p in paths] != digests:
        raise ValueError("A render changed during verification")
    issues = []
    if active_peak < 33 or dry_error:
        issues.append("Dry split does not match the dry-only reference in the active range")
    if max(dry_peak, wet_peak, master_peak) >= 32767:
        issues.append("At least one split or master hit the numeric full-scale limit")
    if sum_error > 2:
        issues.append("Master does not match dry plus wet within two PCM16 steps")
    if dry_tail > 2 or wet_tail < 33:
        issues.append("Tail is not isolated to the wet split")
    fields = ("dry_baseline", "dry_split", "wet_split", "master_split")
    return {
        "input_sha256": dict(zip(fields, digests, strict=True)),
        "frames": frames, "channels": channels, "sample_rate": 44100,
        "active_frames": active_frames, "tail_start_frame": tail_start_frame,
        "dry_error_lsb": dry_error, "master_sum_error_lsb": sum_error,
        "dry_tail_peak_dbfs": _dbfs(dry_tail), "wet_tail_peak_dbfs": _dbfs(wet_tail),
        "wet_peak_dbfs": _dbfs(wet_peak), "master_peak_dbfs": _dbfs(master_peak),
        "technical_pass": not issues, "issues": issues,
        "limits": "Isolated dry/wet split check, not verification of a specific IR or listening.",
    }
