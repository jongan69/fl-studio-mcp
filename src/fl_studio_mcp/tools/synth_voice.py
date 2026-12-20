"""Original oscillator voices for repeatable sample-based production workflows."""

from __future__ import annotations

import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from fl_studio_mcp.tools.audio import measure, run
from fl_studio_mcp.tools.media_publish import publish_media_file

RATE = 48_000
WAVES = ("sine", "triangle", "saw", "square")
PURPOSE = {
    "sub": "Centered sine. Audition it separately from the mid-bass and check mono.",
    "saw": "Detuned saw pair. Keep the wide layer above the centered sub.",
    "wub": "Tempo-synced harmonic movement, not a volume gate. Try a separate clean sub.",
}


@dataclass(frozen=True)
class Oscillator:
    waveform: str
    level: float = 1.0
    semitones: int = 0
    cents: float = 0.0
    pan: float = 0.0


DEFAULTS = {
    "sub": (Oscillator("sine"),),
    "saw": (Oscillator("saw", .65, cents=-9, pan=-.78),
            Oscillator("saw", .65, cents=9, pan=.78)),
    "wub": (Oscillator("saw", .7), Oscillator("square", .3, semitones=12)),
}


def _finite(value: float, low: float, high: float) -> bool:
    return math.isfinite(value) and low <= value <= high


def _terms(o: Oscillator, root: float, cutoff: str | None) -> str:
    frequency = root * 2 ** ((o.semitones + o.cents / 100) / 12)
    limit = min(24, int(16_000 / frequency))
    terms = []
    total = 0.0
    for harmonic in range(1, limit + 1):
        if o.waveform == "sine" and harmonic != 1:
            break
        if o.waveform in ("square", "triangle") and harmonic % 2 == 0:
            continue
        f = frequency * harmonic
        coefficient = 1 / harmonic if o.waveform != "triangle" else (
            (-1) ** (harmonic // 2) / harmonic**2
        )
        wave = f"{coefficient:.12g}*sin(2*PI*{f:.12g}*t)"
        if cutoff is not None:
            # One-pole-like harmonic amplitude rolloff; no resonant phase model.
            wave += f"/sqrt(1+pow({f:.12g}/({cutoff}),4))"
        terms.append(wave)
        total += abs(coefficient)
    return f"({' + '.join(terms)})/{total:.12g}"


def export_synth_voice(
    output: str,
    midi_note: int,
    voice: str = "sub",
    project_bpm: float = 140,
    beats: float = 4.0,
    oscillators: list[Oscillator] | None = None,
    wobble_beats_per_cycle: float | None = None,
    cutoff_low_hz: float = 90,
    cutoff_high_hz: float = 2400,
    attack_ms: float = 12,
    release_ms: float = 60,
) -> dict:
    """Export an original, tuned 48 kHz FL-ready WAV; no DAW edits or overwrite.

    Choose sub, saw or wub, or replace the preset oscillator stack (1–4 voices).
    Optional wobble sweeps harmonic brightness in project-beat units.
    """
    if voice not in DEFAULTS or type(midi_note) is not int or not 24 <= midi_note <= 96:
        raise ValueError("Choose sub, saw or wub, and a MIDI root from 24 to 96")
    if oscillators is not None and not 1 <= len(oscillators) <= 4:
        raise ValueError("Supply one to four oscillators")
    voices = DEFAULTS[voice] if oscillators is None else oscillators
    if any(
        o.waveform not in WAVES or not _finite(o.level, 0, 1)
        or not _finite(o.semitones, -12, 24) or not _finite(o.cents, -50, 50)
        or not _finite(o.pan, -1, 1) for o in voices
    ) or not any(o.level > 0 for o in voices):
        raise ValueError("Unsupported oscillator or empty mix")
    if not _finite(project_bpm, 40, 240) or not _finite(beats, .125, 16):
        raise ValueError("Use 40–240 BPM and a note length of 0.125–16 beats")
    seconds = beats * 60 / project_bpm
    if seconds > 24 or not _finite(attack_ms, 1, 1000) or not _finite(release_ms, 1, 2000):
        raise ValueError("Respect the 24-second maximum and supported envelope bounds")
    if attack_ms + release_ms >= seconds * 1000:
        raise ValueError("Attack and release must fit inside the note")
    if not (30 <= cutoff_low_hz <= cutoff_high_hz <= 12000):
        raise ValueError("Choose an ordered cutoff range between 30 and 12000 Hz")
    period = wobble_beats_per_cycle if wobble_beats_per_cycle is not None else (
        1.0 if voice == "wub" else None
    )
    if period is not None and not _finite(period, .125, 8):
        raise ValueError("Wobble cycles must span 0.125–8 beats")
    cycles_per_second = project_bpm / 60 / period if period is not None else None
    cutoff = (
        f"{cutoff_low_hz:.9g}+{cutoff_high_hz - cutoff_low_hz:.9g}"
        f"*(1-cos(2*PI*{cycles_per_second:.12g}*t))/2"
        if cycles_per_second is not None else None
    )
    frames = round(seconds * RATE)
    envelope = (
        f"max(0,min(1,min(t/{attack_ms / 1000:.10g},"
        f"({(frames - 1) / RATE:.12g}-t)/{release_ms / 1000:.10g})))"
    )
    root = 440 * 2 ** ((midi_note - 69) / 12)
    stack = [_terms(o, root, cutoff) for o in voices]
    divisor = max(1, sum(o.level for o in voices))
    lanes = [
        "+".join(
            f"({shape})*{o.level * (1 - max(0, side * o.pan)):.12g}"
            for o, shape in zip(voices, stack)
        )
        for side in (1, -1)
    ]
    expression = "|".join(f"({lane})*{.78 / divisor:.12g}*{envelope}" for lane in lanes)
    path = Path(output).expanduser()
    if path.suffix.lower() != ".wav":
        raise ValueError("Choose a new .wav destination")
    path = path.parent.resolve(strict=True) / path.name
    if os.path.lexists(path):
        raise FileExistsError(f"WAV destination already exists: {path}")
    with tempfile.TemporaryDirectory(prefix=".synth-voice-", dir=path.parent) as folder:
        staging = Path(folder) / "voice.wav"
        run("ffmpeg", [
            "-v", "error", "-xerror", "-f", "lavfi", "-i",
            f"aevalsrc='{expression}':s={RATE}:c=stereo",
            "-af", f"atrim=end_sample={frames}", "-c:a", "pcm_s24le", str(staging),
        ])
        result = measure(str(staging))
        if (
            int(result["file"]["audio"]["duration_ts"]) != frames
            or not math.isfinite(result["true_peak_dbtp"])
            or result["true_peak_dbtp"] > -1
        ):
            raise RuntimeError("Voice failed length or headroom readback; nothing was saved")
        publish_media_file(staging, path)
    return {
        "path": str(path), "midi_note": midi_note, "root_hz": round(root, 5),
        "sample_rate": RATE, "frames": frames, "project_bpm": project_bpm,
        "voice": voice, "oscillators": [vars(o) for o in voices],
        "wobble_beats_per_cycle": period, "cutoff_hz": [cutoff_low_hz, cutoff_high_hz],
        "envelope_ms": [attack_ms, release_ms],
        "true_peak_dbtp": result["true_peak_dbtp"],
        "sha256": result["file"]["sha256"], "guidance": PURPOSE[voice],
        "limits": "This is a playable sample, not an installed synth or FL preset.",
    }
