"""Verify an isolated native Audio Clip render against the source waveform."""

from __future__ import annotations

import math
import sys
import tempfile
from array import array
from pathlib import Path

from fl_studio_mcp.tools.audio import probe, run
from fl_studio_mcp.tools.stem_separation import _sha256

MAX_LENGTH = 45
MAX_SURROUND = 15


def _wave_info(path: str, max_seconds: int) -> tuple[dict, int, int]:
    src = Path(path).expanduser()
    if not src.is_file() or src.stat().st_size > 100_000_000:
        raise ValueError("Expected a bounded local WAV file")
    info = probe(str(src))
    a = info["audio"]
    rate = int(a["sample_rate"])
    frames = int(a["duration_ts"])
    if (
        info["format"]["format_name"] != "wav"
        or a["codec_name"] not in {"pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le"}
        or rate not in (44100, 48000, 96000) or a["channels"] not in (1, 2)
        or a["time_base"] != f"1/{rate}" or not rate // 8 <= frames <= rate * max_seconds
    ):
        raise ValueError("Expected bounded PCM WAV audio at 44.1, 48 or 96 kHz")
    return info, rate, frames


def _decode(path: str, out: Path, count: int) -> array:
    run("ffmpeg", ["-v", "error", "-xerror", "-n", "-i", path, "-map", "0:a:0",
                   "-c:a", "pcm_f32le", "-f", "f32le", str(out)])
    v = array("f")
    with out.open("rb") as f:
        v.fromfile(f, count)
        if f.read(1):
            raise ValueError("Decoded PCM length differs from metadata")
    if sys.byteorder != "little":
        v.byteswap()
    if any(not math.isfinite(x) for x in v):
        raise ValueError("Non-finite sample data")
    return v


def verify_neutral_clip_render(
    source: str,
    render: str,
    expected_start_seconds: float,
    timing_tolerance_ms: float = 2,
    minimum_snr_db: float = 30,
    native_declick_tail_ms: float = 0,
) -> dict:
    """Qualify one isolated, unprocessed WAV in a saved FL project render.

    Checks alignment, duration, silence outside the clip, and waveform agreement
    after one positive constant gain. Will reject drift even when the render
    has the correct length. Not appropriate for a mix, deliberate effects or resampling.
    """
    if (
        not 0 <= expected_start_seconds <= MAX_SURROUND
        or not 0 <= timing_tolerance_ms <= 10
        or not 18 <= minimum_snr_db <= 80
        or not 0 <= native_declick_tail_ms <= 20
    ):
        raise ValueError("Invalid start, timing tolerance, SNR or 0–20 ms declick tail")
    a, rate, n = _wave_info(source, MAX_LENGTH)
    b, rate_b, m = _wave_info(render, MAX_LENGTH + MAX_SURROUND + 5)
    channels = a["audio"]["channels"]
    if rate != rate_b or channels != b["audio"]["channels"]:
        raise ValueError("Match the source and render sample rate and channel geometry")
    expected = round(expected_start_seconds * rate)
    tol = round(timing_tolerance_ms * rate / 1000)
    first, last = max(0, expected - tol), min(m - n, expected + tol)
    if first > last or m - expected - n > rate * 5:
        raise ValueError("No complete isolated clip within the expected interval and tail")
    with tempfile.TemporaryDirectory(prefix=".clip-fidelity-") as tmp:
        src = _decode(a["path"], Path(tmp) / "input.f32le", n * channels)
        dst = _decode(b["path"], Path(tmp) / "render.f32le", m * channels)
    if any(_sha256(Path(item["path"])) != item["sha256"] for item in (a, b)):
        raise ValueError("One of the WAV files changed during verification")
    x2 = sum(x * x for x in src)
    if x2 < 1e-8 * len(src):
        raise ValueError("The source is too quiet to qualify")
    # Sample a bounded, cross-clip set of times so the offset check cannot favor
    # just one transient. Then independently evaluate *all* decoded samples.
    step = max(1, n // 600)
    samples = [(j, src[j]) for i in range(0, n, step)
               for j in range(i * channels, (i + 1) * channels)]
    subset_energy = sum(v * v for _, v in samples)
    if subset_energy < 1e-9:
        raise ValueError("Source is too sparse for a stable alignment proof")

    def rank(frame):
        offset = frame * channels
        dot = y2 = 0.0
        for i, x in samples:
            y = dst[offset + i]
            dot += x * y
            y2 += y * y
        corr = dot / math.sqrt(subset_energy * y2) if y2 > 0 else -1.0
        return corr - abs(frame - expected) * 1e-10

    actual = max(range(first, last + 1), key=rank)
    begin, limit = actual * channels, (actual + n) * channels
    cut = memoryview(dst)[begin:limit]
    target_energy = sum(v * v for v in cut)
    inner = sum(x * y for x, y in zip(src, cut, strict=True))
    gain = inner / x2
    fitted = gain**2 * x2
    residual = sum((y - gain * x) ** 2 for x, y in zip(src, cut, strict=True))
    ratio = 10 * math.log10(fitted / residual) if fitted > 0 and residual > 0 else None
    tail_end = limit + round(native_declick_tail_ms * rate / 1000) * channels
    declick_peak = max((abs(v) for v in memoryview(dst)[limit:tail_end]), default=0)
    outside_peak = max(
        max((abs(v) for v in memoryview(dst)[:begin]), default=0),
        max((abs(v) for v in memoryview(dst)[tail_end:]), default=0),
    )
    issues = []
    if gain <= 0 or not 0.05 <= gain <= 4:
        issues.append("Unexpected polarity, missing source, or out-of-range gain")
    if target_energy < 1e-9 or (residual > 0 and (ratio is None or ratio < minimum_snr_db)):
        issues.append("Rendered waveform differs beyond a single constant gain")
    if declick_peak > 0.018:
        issues.append("The allowed native declick tail is louder than -35 dBFS")
    if outside_peak > 0.002:
        issues.append("Signal is present outside the placed clip")
    return {
        "source_sha256": a["sha256"], "render_sha256": b["sha256"], "sample_rate": rate,
        "source_frames": n, "render_frames": m, "expected_start_frame": expected,
        "fitted_start_frame": actual, "start_error_ms": round((actual - expected) / rate * 1000, 4),
        "linear_gain": round(gain, 6), "gain_matched_snr_db": round(ratio, 3) if ratio else ratio,
        "sample_exact_up_to_gain": residual == 0 and gain > 0,
        "outside_peak_dbfs": round(20 * math.log10(outside_peak), 3) if outside_peak else None,
        "declick_tail_peak_dbfs": round(20 * math.log10(declick_peak), 3) if declick_peak else None,
        "technical_pass": not issues, "issues": issues,
        "limits": "Verifies one isolated neutral render, not broader FL project compatibility.",
    }
