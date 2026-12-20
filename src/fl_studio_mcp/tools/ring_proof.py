"""Check a native two-tone ring-modulator render and two null controls."""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

from fl_studio_mcp.tools.clip_fidelity import _decode, _wave_info
from fl_studio_mcp.tools.stem_separation import _sha256


def verify_ring_mod_render(
    ring_render: str,
    carrier_muted_render: str,
    modulator_muted_render: str,
    carrier_hz: int = 700,
    modulator_hz: int = 1100,
    test_start_seconds: float = 0.25,
) -> dict:
    """Check one steady-state second and both entire null bounces.

    Supply three aligned native WAV bounces from the same project and bus,
    made with deterministic test tones. This tests sum/difference sidebands,
    not project routing provenance or an arbitrary song render.
    """
    if not (
        50 <= carrier_hz <= 8000 and 50 <= modulator_hz <= 8000
        and abs(carrier_hz - modulator_hz) >= 30
        and 0 <= test_start_seconds <= 5
    ):
        raise ValueError("Use well-separated integer tones and a 0–5 second test start")
    difference, total = abs(carrier_hz - modulator_hz), carrier_hz + modulator_hz
    if {difference, total} & {carrier_hz, modulator_hz}:
        raise ValueError("Choose tones whose sidebands do not overlap the original tones")
    files = (ring_render, carrier_muted_render, modulator_muted_render)
    metadata = [_wave_info(path, 12) for path in files]
    ref, rate, frames = metadata[0]
    channels = ref["audio"]["channels"]
    if any((r, n, info["audio"]["channels"]) != (rate, frames, channels)
           for info, r, n in metadata[1:]):
        raise ValueError("All three bounces must have equal rate, length and channel count")
    if len({item[0]["path"] for item in metadata}) != 3:
        raise ValueError("Supply distinct render files")
    start = round(test_start_seconds * rate)
    if start + rate > frames:
        raise ValueError("The complete one-second steady interval must be inside each bounce")

    with tempfile.TemporaryDirectory(prefix=".ring-proof-") as tmp:
        rendered, no_carrier, no_modulator = [
            _decode(info["path"], Path(tmp) / f"{i}.pcm", frames * channels)
            for i, (info, _, _) in enumerate(metadata)
        ]
    if any(_sha256(Path(info["path"])) != info["sha256"] for info, _, _ in metadata):
        raise ValueError("A bounce changed during verification")

    def rms_tone(values, hz):
        step = math.tau * hz / rate
        cos = sum(value * math.cos(i * step) for i, value in enumerate(values))
        sin = sum(value * math.sin(i * step) for i, value in enumerate(values))
        return math.sqrt(2) * math.hypot(cos, sin) / rate

    def db(amplitude):
        return round(20 * math.log10(amplitude), 3) if amplitude else None

    nulls = [max(map(abs, samples)) for samples in (no_carrier, no_modulator)]
    issues = []
    for label, peak in zip(("Carrier muted", "Modulator muted"), nulls, strict=True):
        if peak > 2 / 32768:
            issues.append(f"{label} bounce is not silent within two PCM16 steps")
    reports = []
    for ch in range(channels):
        samples = rendered[start * channels + ch:(start + rate) * channels:channels]
        power = sum(s * s for s in samples) / rate
        tones = [rms_tone(samples, hz) for hz in (difference, total, carrier_hz, modulator_hz)]
        weakest = min(tones[:2])
        residue = math.sqrt(max(0, power - tones[0] ** 2 - tones[1] ** 2))
        if weakest < 0.001 or max(tones[:2]) > 2 * weakest:
            issues.append(f"Channel {ch + 1}: missing or imbalanced sidebands")
        if max(tones[2:]) > 0.01 * weakest:
            issues.append(f"Channel {ch + 1}: original tone leakage")
        if residue > 0.04 * weakest:
            issues.append(f"Channel {ch + 1}: unexpected spectral energy")
        reports.append({
            "channel": ch + 1,
            "sidebands_dbfs_rms": [db(value) for value in tones[:2]],
            "input_tones_dbfs_rms": [db(value) for value in tones[2:]],
            "residual_dbfs_rms": db(residue),
        })
    if max(map(abs, rendered)) >= 0.999:
        issues.append("Ring bounce is clipped or lacks headroom")
    return {
        "technical_pass": not issues, "issues": issues,
        "sideband_hz": [difference, total],
        "channels": reports,
        "carrier_muted_peak_dbfs": db(nulls[0]),
        "modulator_muted_peak_dbfs": db(nulls[1]),
        "input_sha256": [info["sha256"] for info, _, _ in metadata],
        "limits": "Qualifies rendered audio only; does not establish native routing provenance.",
    }
