"""Independent pitch evidence inside reviewed, monophonic bass windows."""

from __future__ import annotations

import math
import sys
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

from fl_studio_mcp.tools.audio import run
from fl_studio_mcp.tools.stem_notes import _arrangement_source
from fl_studio_mcp.tools.stem_separation import _sha256

RATE = 3200


@dataclass(frozen=True)
class BassWindow:
    start_seconds: float
    end_seconds: float


def _frequency(section: array, lo: float, hi: float) -> tuple[float, float] | None:
    mid = sum(section) / len(section)
    x = [v - mid for v in section]
    energy = sum(v * v for v in x)
    if energy <= len(x) * 80**2:
        return None
    buf = [0.0]
    for v in x:
        buf.append(buf[-1] + v * v)
    left = max(2, math.floor(RATE / hi) - 1)
    right = min(RATE // 20 + 1, math.ceil(RATE / lo) + 1, len(x) // 2)
    corr = {}
    for k in range(left, right + 1):
        denominator = math.sqrt(buf[len(x) - k] * (buf[-1] - buf[k]))
        corr[k] = (sum(a * b for a, b in zip(x[:-k], x[k:])) / denominator
                   if denominator > 0 else 0)
    peaks = [
        (k, corr[k]) for k in range(left + 1, right)
        if corr[k] > corr[k - 1] and corr[k] >= corr[k + 1] and corr[k] >= .80
    ]
    if not peaks:
        return None
    strongest = max(c for _, c in peaks)
    k, corr_at = next((k, c) for k, c in peaks if c >= strongest - .025)
    difference = corr[k - 1] - 2 * corr_at + corr[k + 1]
    offset = .5 * (corr[k - 1] - corr[k + 1]) / difference if difference < 0 else 0
    frequency = RATE / (k + max(-.5, min(.5, offset)))
    if not lo <= frequency <= hi:
        return None
    # A near-period at twice the frequency with a weak fundamental could be an octave ambiguity.
    half_lag = round(k / 2)
    if half_lag in corr and corr[half_lag] >= .92:
        return None
    return frequency, corr_at


def bass_window_evidence(
    source: str,
    windows: list[BassWindow],
    lowest_midi: int = 21,
    highest_midi: int = 52,
    channel: str = "left",
) -> dict:
    """Check likely bass pitch in user-supplied windows without inventing note boundaries.

    Built for steady, isolated bass notes. Reports unknown on low energy or
    conflicting pitch estimates; not a polyphonic tracker or a MIDI exporter.
    """
    if not 21 <= lowest_midi < highest_midi <= 64 or not 1 <= len(windows) <= 64:
        raise ValueError("Use a valid bass pitch range and up to 64 reviewed windows")
    if channel not in ("left", "right"):
        raise ValueError("Choose the left or right channel for bass evidence")
    src, duration, digest = _arrangement_source(source)
    if any(
        not 0 <= w.start_seconds < w.end_seconds <= duration
        or not .105 <= w.end_seconds - w.start_seconds <= 2
        for w in windows
    ):
        raise ValueError("Use windows from 105 ms to 2 seconds within the stem")
    low, high = (440 * 2 ** ((n - 69) / 12)
                 for n in (lowest_midi - .49, highest_midi + .49))
    with tempfile.TemporaryDirectory(prefix=".bass-evidence-") as directory:
        pcm = Path(directory) / "measure.wav"
        # Left is also channel zero for mono files.
        if channel == "right":
            args = ["-af", f"pan=mono|c0=c1,aresample={RATE}"]
        else:
            args = ["-af", f"pan=mono|c0=c0,aresample={RATE}"]
        run("ffmpeg", ["-v", "error", "-xerror", "-i", str(src), *args,
                       "-ar", str(RATE), "-c:a", "pcm_s16le", str(pcm)])
        with wave.open(str(pcm), "rb") as wav:
            out = array("h")
            out.frombytes(wav.readframes(wav.getnframes()))
            if sys.byteorder != "little":
                out.byteswap()

    rows = []
    for w in windows:
        start, end = (round(t * RATE) for t in (w.start_seconds, w.end_seconds))
        length = end - start
        span = min(round(.145 * RATE), round(length * .72))
        left = start + round(length * .10)
        right = end - span - round(length * .10)
        parts = [_frequency(out[i:i+span], low, high) for i in (left, right)]
        found = [12 * math.log2(p[0] / 440) + 69 for p in parts if p is not None]
        row = {"start_seconds": w.start_seconds, "end_seconds": w.end_seconds}
        if len(found) != 2 or abs(found[0] - found[1]) > .35:
            rows.append({**row, "status": "unknown", "midi": None,
                         "evidence_midi": [round(n, 3) for n in found]})
            continue
        target = sum(found) / 2
        rows.append({**row, "status": "stable_periodic_pitch", "midi": round(target),
                     "hz": round(440 * 2 ** ((target - 69) / 12), 3),
                     "cents_offset": round((target - round(target)) * 100, 1),
                     "evidence_midi": [round(n, 3) for n in found]})
    if _sha256(src) != digest:
        raise ValueError("Source changed during analysis")
    return {"source_sha256": digest, "rows": rows,
            "limits": "Periodicity is not certainty. Verify octaves, slides, pitch changes and "
                      "bleed against the isolated audio before committing a MIDI replacement."}
