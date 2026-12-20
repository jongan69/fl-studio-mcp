"""Small, deterministic note-level controls for writing editable arrangements."""

from __future__ import annotations

import math
from dataclasses import dataclass

COLORS = ("profile", "triad", "seventh", "add9", "sus2", "sus4", "major", "minor", "maj7", "min7")


@dataclass(frozen=True)
class ChordBar:
    degree: int
    color: str = "profile"
    bass_degree: int | None = None


@dataclass(frozen=True)
class LeadNote:
    beat: float
    duration: float
    midi: int
    velocity: int = 92


def validate_progression(bars: int, chords: list[ChordBar] | None) -> None:
    if chords is None:
        return
    if not 1 <= len(chords) <= bars or bars % len(chords):
        raise ValueError("Use a progression whose bar count divides the sketch length")
    for chord in chords:
        if (
            type(chord.degree) is not int or not 1 <= chord.degree <= 7
            or chord.color not in COLORS
            or (chord.bass_degree is not None and (
                type(chord.bass_degree) is not int or not 1 <= chord.bass_degree <= 7
            ))
        ):
            raise ValueError("Use degrees 1–7 and a supported chord color")


def chord_pitches(
    tonic: int, scale: tuple[int, ...], chord: ChordBar, style: str
) -> tuple[int, ...]:
    degree = chord.degree - 1
    color = chord.color
    if color == "profile":
        color = "seventh" if style == "sevenths" else "triad"
    absolute = {
        "sus2": (0, 2, 7), "sus4": (0, 5, 7),
        "major": (0, 4, 7), "minor": (0, 3, 7),
        "maj7": (0, 4, 7, 11), "min7": (0, 3, 7, 10),
    }
    if color in absolute:
        return tuple(60 + tonic + scale[degree] + i for i in absolute[color])
    offsets = {"triad": (0, 2, 4), "seventh": (0, 2, 4, 6), "add9": (0, 2, 4, 8)}[color]
    return tuple(60 + tonic + scale[(degree + i) % 7] + 12 * ((degree + i) // 7) for i in offsets)


def closest_voicing(notes: tuple[int, ...], before: tuple[int, ...] | None) -> tuple[int, ...]:
    """Choose a compact inversion; prioritize audible top-line and individual motion."""
    pitches = tuple(sorted(set(n % 12 for n in notes)))
    candidates = []
    for low in range(52, 78):
        if low % 12 not in pitches:
            continue
        ordered = tuple(sorted(low + (p - low) % 12 for p in pitches))
        if ordered[-1] <= 88:
            candidates.append(ordered)

    def cost(candidate):
        center = abs(sum(candidate) / len(candidate) - 65)
        if before is None:
            return center, candidate
        # Use nearest counterpart if adding/removing a chord voice.
        if len(before) == len(candidate):
            movement = sum(abs(a - b) for a, b in zip(before, candidate))
        else:
            movement = sum(min(abs(a - b) for b in before) for a in candidate)
        return movement + 2 * abs(candidate[-1] - before[-1]) + center / 4, candidate

    return min(candidates, key=cost)


def melody_events(notes: list[LeadNote], ppq: int, terminal: int) -> list[tuple[int, ...]]:
    if not 1 <= len(notes) <= 512:
        raise ValueError("Supply 1–512 lead notes")
    events = []
    for n in notes:
        if (
            not all(math.isfinite(v) for v in (n.beat, n.duration))
            or not 0 <= n.beat < terminal / ppq
            or not 1 / ppq <= n.duration <= terminal / ppq
            or n.beat + n.duration > terminal / ppq + 1e-9
            or type(n.midi) is not int or not 0 <= n.midi <= 127
            or type(n.velocity) is not int or not 1 <= n.velocity <= 127
        ):
            raise ValueError("Lead note timing, pitch or velocity is outside the sketch")
        start, end = round(n.beat * ppq), round((n.beat + n.duration) * ppq)
        if end <= start:
            raise ValueError("Lead note is shorter than one tick after quantization")
        events.append((start, end, n.midi, n.velocity))
    ends: dict[int, int] = {}
    for start, end, midi, _ in sorted(events):
        if start < ends.get(midi, 0):
            raise ValueError("Lead notes of the same pitch must not overlap")
        ends[midi] = end
    return events
