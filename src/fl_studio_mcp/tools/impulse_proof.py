"""Identify two distinct custom convolution impulse responses in saved bounces."""

from __future__ import annotations

import math
from pathlib import Path

from fl_studio_mcp.tools.stem_separation import _pcm, _samples, _sha256

_MAX_RENDER_FRAMES = 5 * 44100
_MAX_IR_FRAMES = 44100


def _read_pcm(path: Path, max_frames: int):
    digest = _sha256(path) if path.is_file() and path.stat().st_size <= 4 * max_frames + 65536 else None
    if digest is None:
        raise ValueError("Use bounded 44.1 kHz PCM16 test WAVs")
    with _pcm(path) as stream:
        frames, channels = stream.getnframes(), stream.getnchannels()
        if frames > max_frames:
            raise ValueError("Use bounces no longer than 5 seconds and an IR at most 1 second")
        samples = _samples(stream.readframes(frames))
    if len(samples) != frames * channels or _sha256(path) != digest:
        raise ValueError("Probe WAV was incomplete or changed")
    return frames, channels, samples, digest


def _taps(signal, max_taps, minimum):
    taps = {i: n for i, n in enumerate(signal) if n}
    if not minimum <= len(taps) <= max_taps or max(map(abs, taps.values())) < 128:
        raise ValueError("Use distinct authored sparse impulses, not music, dither or a dense IR")
    return taps


def _expected(drive, impulse, length, latency):
    if max(drive) + max(impulse) + latency >= length:
        raise ValueError("Bounce is missing the end of the expected convolution")
    expected = {}
    for start, amplitude in drive.items():
        for offset, coefficient in impulse.items():
            at = start + offset + latency
            expected[at] = expected.get(at, 0) + amplitude * coefficient
    return {i: n for i, n in expected.items() if n}


def _compare(expected, output, energy):
    ref_energy = sum(v * v for v in expected.values())
    if not ref_energy:
        raise ValueError("Expected wet trace is silent")
    dot = sum(output[i] * v for i, v in expected.items())
    residual = energy * ref_energy - dot * dot
    exact = residual == 0 and energy > 0 and dot > 0
    snr = 10 * math.log10((dot * dot) / residual) if dot and residual else None
    gain = 32768 * dot / ref_energy
    return {
        "positive_gain": gain > 0, "fitted_gain": round(gain, 8),
        "fit_snr_db": round(snr, 3) if snr is not None else None,
        "exact_up_to_positive_gain": exact,
    }


def verify_custom_impulse_ab(
    dry_probe: str,
    dry_a: str,
    dry_b: str,
    wet_a: str,
    wet_b: str,
    ir_a: str,
    ir_b: str,
    latency_frames: int = 0,
) -> dict:
    """Verify distinct authored sparse convolution IRs against aligned PCM16 split bounces.

    Provide a dry impulse probe, one dry and wet-only split for each setting,
    and the exact two mono/stereo sparse IR source files. The same explicit
    integer latency applies to both settings; no alignment search or limiting.
    This proves matching rendered audio, not the plug-in identity or how it was set.
    """
    if type(latency_frames) is not int or not 0 <= latency_frames <= 4096:
        raise ValueError("Specify a matching integer latency from 0 to 4096 frames")
    file_args = (dry_probe, dry_a, dry_b, wet_a, wet_b, ir_a, ir_b)
    paths = [Path(arg).expanduser().resolve(strict=True) for arg in file_args]
    if len(set(paths)) != len(paths):
        raise ValueError("Use separate source, dry/wet bounces and IR files")
    pcm = [_read_pcm(p, _MAX_RENDER_FRAMES if i < 5 else _MAX_IR_FRAMES)
           for i, p in enumerate(paths)]
    frames, channels, drive, _ = pcm[0]
    if any((n, ch) != (frames, channels) for n, ch, _, _ in pcm[1:5]):
        raise ValueError("Dry and wet bounces must match probe rate, length and channel count")
    if any(r[1] not in (1, channels) for r in pcm[5:]):
        raise ValueError("Each IR must be mono or match the probe's channel count")
    controls = [max(abs(a - b) for a, b in zip(drive, current, strict=True))
                for _, _, current, _ in pcm[1:3]]
    issues = []
    if max(controls) > 2:
        issues.append("Dry A or dry B changed by more than two PCM16 steps")
    checks = []
    for ch in range(channels):
        source = _taps(drive[ch::channels], 16, 1)
        refs = [
            _expected(source, _taps(wav[ch % n::n], 64, 2), frames, latency_frames)
            for _, n, wav, _ in pcm[5:]
        ]
        for k, (setting, record) in enumerate(zip(("A", "B"), pcm[3:5], strict=True)):
            samples = record[2][ch::channels]
            energy = sum(n * n for n in samples)
            peak = max(map(abs, samples))
            matched = _compare(refs[k], samples, energy)
            swapped = _compare(refs[1 - k], samples, energy)
            quality = matched["fit_snr_db"]
            cross = swapped["fit_snr_db"]
            if (not matched["positive_gain"] or peak < 128 or peak >= 32736
                    or (not matched["exact_up_to_positive_gain"]
                        and (quality is None or quality < 36))):
                issues.append(f"Wet {setting} channel {ch + 1} is not its expected un-clipped response")
            if (swapped["exact_up_to_positive_gain"] or (cross is not None and cross >= 20)
                    or (cross is None and swapped["fitted_gain"] != 0)):
                issues.append(f"Wet {setting} channel {ch + 1} does not distinguish the two IRs")
            checks.append({
                "setting": setting, "channel": ch + 1, "wet_peak_pcm16": peak,
                "matching_ir": matched, "swapped_ir": swapped,
            })
    if any(_sha256(p) != item[3] for p, item in zip(paths, pcm, strict=True)):
        raise ValueError("A probe or render changed during verification")
    return {
        "technical_pass": not issues, "issues": issues, "latency_frames": latency_frames,
        "dry_max_error_pcm16": {"A": controls[0], "B": controls[1]}, "checks": checks,
        "input_sha256": dict(zip(("dry_probe","dry_a","dry_b","wet_a","wet_b","ir_a","ir_b"),
                                 (item[3] for item in pcm), strict=True)),
        "limits": "Controlled PCM16 render proof only; not a live plugin or project receipt.",
    }
