"""Compile a genre palette into non-destructive, editable Standard MIDI."""

from __future__ import annotations

import io
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import mido

from fl_studio_mcp.tools.genre_blend import PROFILES, plan_genre_blend
from fl_studio_mcp.tools.harmony import (
    ChordBar,
    LeadNote,
    chord_pitches,
    closest_voicing,
    melody_events,
    validate_progression,
)
from fl_studio_mcp.tools.media_publish import publish_media_file

PPQ = 480
STEP = PPQ // 4
BAR = 4 * PPQ
ROOTS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLATS = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#"}
ROLES = ("drums", "bass", "harmony", "texture")
CHANNELS = (9, 0, 1, 2)
# Start positions in sixteenth notes, gates in sixteenth notes.
BASS = {
    "offbeat": ((2, 6, 10, 14), 1, 0),
    "syncopated": ((2, 7, 10, 15), 1, 0),
    "rolling": ((1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15), 1, 0),
    "octaves": ((2, 4, 7, 10, 12, 15), 1, 12),
    "sub": ((0, 10), 5, 0),
    "answers": ((0, 6, 11, 14), 2, 12),
    "support": ((2, 10), 3, 0),
}
BASS_STYLE = {
    "psytrance": "rolling", "classic-trance": "rolling",
    "deep-house": "syncopated", "tech-house": "syncopated",
    "breakbeats": "syncopated", "disco-house": "octaves",
    "dubstep-brostep": "answers", "electro-house": "answers",
    "trap": "sub", "drum-and-bass": "sub", "melodic-dubstep": "sub",
    "sadboi": "support", "tribal-circuit": "support", "hardstyle": "support",
}
HARMONY_STYLE = {
    "classic-house": "sevenths", "deep-house": "sevenths",
    "disco-house": "stabs", "future-house": "stabs", "bounce-house": "stabs",
    "melodic-dubstep": "lifted", "melodic-circuit": "lifted", "sadboi": "lifted",
    "trouse": "arp", "classic-trance": "arp", "progressive-trance": "arp",
    "psytrance": "sparse", "tech-house": "sparse", "trap": "sparse",
    "big-room": "sparse", "dubstep-brostep": "sparse",
}
SWELL = {"trouse", "progressive-trance", "classic-trance", "progressive-melodic-house",
         "melodic-dubstep", "sadboi"}
BREAK = {"big-room", "hardstyle", "classic-trance", "melodic-dubstep", "dubstep-brostep"}


@dataclass(frozen=True)
class EDMSection:
    kind: str
    bars: int
    label: str | None = None
    mute_roles: tuple[str, ...] = ()


SECTIONS = ("intro", "groove", "breakdown", "build", "drop", "outro")


def _section_layout(bars, sections):
    if sections is None:
        if bars not in (4, 8, 16):
            raise ValueError("A sketch without sections uses 4, 8 or 16 bars")
        return []
    if not 2 <= len(sections) <= 24 or type(bars) is not int or not 8 <= bars <= 128:
        raise ValueError("Use 2–24 sections spanning 8–128 bars")
    at = 0
    layout = []
    for section in sections:
        if (
            section.kind not in SECTIONS or type(section.bars) is not int
            or not 2 <= section.bars <= 32
        ):
            raise ValueError("Each section needs a valid kind and 2–32 bars")
        label = section.label if section.label is not None else section.kind.title()
        if (
            not 1 <= len(label) <= 40 or not label.isascii()
            or not label.isprintable() or not label.strip()
        ):
            raise ValueError("Use a printable ASCII section label of 1–40 characters")
        mutes = set(section.mute_roles)
        if mutes - set(ROLES) or len(mutes) != len(section.mute_roles):
            raise ValueError("Mute distinct generated roles: drums, bass, harmony or texture")
        layout.append({"kind": section.kind, "label": label, "start_bar": at + 1,
                       "bars": section.bars, "mute_roles": list(section.mute_roles)})
        at += section.bars
    if at != bars:
        raise ValueError("Section lengths must add up to the requested total bars")
    return layout


def _section_score(scores, layout):
    by_bar = []
    for section in layout:
        by_bar.extend((section, local) for local in range(section["bars"]))
    arranged = [[] for _ in scores]
    for i, (role, events) in enumerate(zip(ROLES, scores, strict=True)):
        for start, end, pitch, velocity in events:
            section, local = by_bar[start // BAR]
            kind, length = section["kind"], section["bars"]
            if role in section["mute_roles"]:
                continue
            if kind == "breakdown" and role in ("drums", "bass"):
                continue
            if kind == "build":
                if role == "bass" or (role == "drums" and pitch == 36):
                    continue
                # The authored snare roll below owns the buildup snare lane.
                if role == "drums" and pitch == 38:
                    continue
                if local == length - 1:
                    gap = (start // BAR + 1) * BAR - 2 * STEP
                    if start >= gap:
                        continue
                    end = min(end, gap)
            if kind == "intro" and local < length // 2 and role in ("bass", "harmony"):
                continue
            if kind == "outro" and role in ("harmony", "texture"):
                continue
            if kind == "outro" and local >= length // 2 and role == "bass":
                continue
            vel = max(1, min(127, velocity + {
                "intro": -16, "groove": 0, "breakdown": -12,
                "build": -10 + round(12 * local / (length - 1)),
                "drop": 9, "outro": -12,
            }[kind]))
            arranged[i].append((start, end, pitch, vel))
    for bar, (section, local) in enumerate(by_bar):
        if section["kind"] != "build" or "drums" in section["mute_roles"]:
            continue
        length = section["bars"]
        interval = 4 if local < length / 2 else 2 if local < length - 1 else 1
        end_step = 14 if local == length - 1 else 16
        for step in range(0, end_step, interval):
            start = bar * BAR + step * STEP
            velocity = min(106, 54 + round(30 * local / (length - 1)) + step)
            arranged[0].append((start, start + STEP // 3, 38, velocity))
    return arranged


def _score(
    plan: dict, root: int, mode: str, bars: int,
    progression: list[ChordBar] | None, voice_leading: bool, sectional: bool = False,
) -> list[list[tuple[int, ...]]]:
    roles = {role: data["profile"] for role, data in plan["roles"].items()}
    scale = (0, 2, 3, 5, 7, 8, 10) if mode == "minor" else (0, 2, 4, 5, 7, 9, 11)
    cycle = (0, 5, 2, 6) if mode == "minor" else (0, 4, 5, 3)
    tracks: list[list[tuple[int, ...]]] = [[] for _ in ROLES]
    previous: tuple[int, ...] | None = None
    for bar in range(bars):
        chord = progression[bar % len(progression)] if progression else None
        degree = chord.degree - 1 if chord else cycle[bar % 4]
        bass_degree = chord.bass_degree - 1 if chord and chord.bass_degree else degree
        rest = not sectional and roles["arrangement"] in BREAK and bar == bars // 2 - 1
        fill = bar % 4 == 3 and not rest

        def note(track, step, gate, pitch, velocity):
            start = bar * BAR + round(step * STEP)
            end = min((bar + 1) * BAR, start + round(gate * STEP))
            tracks[track].append((start, end, pitch, velocity))

        drum = roles["drums"]
        if not rest:
            for part, pitch, velocity in (("kick", 36, 104), ("snare_or_clap", 38, 94),
                                          ("hat", 42, 68)):
                for index, step in enumerate(plan["grid"][part]):
                    delay = 0.12 if part == "hat" and drum in {"deep-house", "disco-house"} else 0
                    note(0, step - 1 + delay, .35, pitch, velocity - (index % 2) * 12)
            if drum == "tribal-circuit":
                for step in (3, 6, 11, 14):
                    note(0, step, .4, 64, 79)
            if drum == "trap" and fill:
                for step in (14.5, 15.25, 15.75):
                    note(0, step, .18, 42, 60)
            elif fill:
                note(0, 15.5, .25, 38, 51)
            bass = roles["bass"]
            # A pitched hardstyle kick tail normally supplies the low end.
            if bass != "hardstyle":
                steps, gate, jump = BASS[BASS_STYLE.get(bass, "offbeat")]
                for index, step in enumerate(steps):
                    pitch = 36 + root + scale[bass_degree] + (index % 2) * jump
                    note(1, step, gate * .85, pitch, 89)

        def chord_tone(offset: int) -> int:
            index = degree + offset
            return 60 + root + scale[index % 7] + 12 * (index // 7)

        harmony = HARMONY_STYLE.get(roles["harmony"], "sustain")
        shape = chord_pitches(root, scale, chord or ChordBar(degree + 1), harmony)
        if voice_leading:
            shape = closest_voicing(shape, previous)
            previous = shape
        if harmony == "arp":
            pitches = (
                (*shape, shape[0] + 12) if chord or voice_leading
                else tuple(chord_tone(i) for i in (0, 2, 4, 7))
            )
            for step in range(0, 16, 2):
                note(2, step, 1.15, pitches[step // 2 % len(pitches)], 80)
        else:
            timing = {
                "sevenths": ((2, 4), (10, 3)),
                "stabs": ((2, 1), (7, 1), (10, 1)),
                "lifted": ((0, 15),),
                "sparse": ((0, 4),),
                "sustain": ((0, 14),),
            }[harmony]
            for step, gate in timing:
                for pitch in shape:
                    note(2, step, gate, pitch, 77)
                if harmony == "lifted" and chord is None and not voice_leading:
                    note(2, step, gate, chord_tone(9), 82)

        texture = roles["texture"]
        high, middle = (shape[-1] + 12, shape[1] + 12) if chord else (
            chord_tone(11), chord_tone(9)
        )
        if texture in SWELL:
            note(3, 4, 11, high, 59)
        elif texture in {"tropical-house", "disco-house", "future-house"}:
            for step, pitch in ((5, high), (12, middle)):
                note(3, step, 1.2, pitch, 67)
        elif bar % 2 == 1:
            note(3, 13, 1.5, high, 60)
    return tracks


def export_genre_midi(
    anchor: str,
    project_bpm: float,
    output: str,
    tonic: str,
    mode: str = "minor",
    bars: int = 8,
    secondary: list[str] | None = None,
    role_sources: dict[str, str] | None = None,
    progression: list[ChordBar] | None = None,
    voice_leading: bool = False,
    melody: list[LeadNote] | None = None,
    sections: list[EDMSection] | None = None,
) -> dict:
    """Export an original MIDI sketch into a new .mid; never changes a live project.

    Specify a key and one role source at a time for controlled A/B comparisons.
    For an 8–128 bar song draft, supply a named sectional form. Section moves
    only modify generated backing roles; supplied lead notes retain exact timing.
    Tracks carry editable notes, not plugins or audio.
    """
    name = tonic.strip().upper().replace("♯", "#").replace("♭", "B")
    name = FLATS.get(name, name)
    if name not in ROOTS or mode not in ("minor", "major") or type(bars) is not int:
        raise ValueError("Choose a note-name tonic, major or minor, and an integer bar count")
    layout = _section_layout(bars, sections)
    validate_progression(bars, progression)
    lead = melody_events(melody, PPQ, bars * BAR) if melody is not None else None
    plan = plan_genre_blend(anchor, project_bpm, secondary, role_sources)
    if plan["grid"] is None:
        raise ValueError("Assign drums from a named rhythmic profile before exporting")
    path = Path(output).expanduser()
    if path.suffix.lower() != ".mid":
        raise ValueError("FL Studio imports .mid; choose a new MIDI destination")
    path = path.parent.resolve(strict=True) / path.name
    if os.path.lexists(path):
        raise FileExistsError(f"MIDI destination already exists: {path}")
    file = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    conductor = file.add_track("Tempo")
    conductor.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(project_bpm)))
    conductor.append(mido.MetaMessage("time_signature", numerator=4, denominator=4))
    terminal = bars * BAR
    previous_marker = 0
    for section in layout:
        tick = (section["start_bar"] - 1) * BAR
        conductor.append(mido.MetaMessage("marker", text=section["label"],
                                          time=tick - previous_marker))
        previous_marker = tick
    conductor.append(mido.MetaMessage("end_of_track", time=terminal - previous_marker))
    scores = _score(plan, ROOTS.index(name), mode, bars, progression, voice_leading, bool(layout))
    if layout:
        scores = _section_score(scores, layout)
    roles, channels = ROLES, CHANNELS
    if lead is not None:
        scores.append(lead)
        roles, channels = (*ROLES, "lead"), (*CHANNELS, 3)
    receipts = {}
    for role, channel, notes in zip(roles, channels, scores):
        style = plan["roles"][role]["profile"] if role != "lead" else None
        track_name = f"{role.title()} - {PROFILES[style].label}" if style else "Lead Melody"
        track = file.add_track(track_name)
        events = []
        for start, end, pitch, velocity in notes:
            events.extend([(start, True, pitch, velocity), (end, False, pitch, 0)])
        prev = 0
        for tick, on, pitch, velocity in sorted(events):
            track.append(mido.Message(
                "note_on" if on else "note_off",
                channel=channel, note=pitch, velocity=velocity, time=tick - prev,
            ))
            prev = tick
        track.append(mido.MetaMessage("end_of_track", time=terminal - prev))
        receipts[role] = {"style": style, "channel": channel + 1, "notes": len(notes)}

    # Verify parsing before publishing; hard link is atomic and will never replace a file.
    payload = io.BytesIO()
    file.save(file=payload)
    checked = mido.MidiFile(file=io.BytesIO(payload.getvalue()))
    if len(checked.tracks) != len(roles) + 1 or any(
        sum(m.time for m in t) != terminal for t in checked.tracks
    ):
        raise RuntimeError("MIDI readback failed")
    with tempfile.TemporaryDirectory(prefix=".genre-midi-", dir=path.parent) as staging:
        temp = Path(staging) / "sketch.mid"
        temp.write_bytes(payload.getvalue())
        publish_media_file(temp, path)
    warnings = list(plan["warnings"])
    if not scores[1]:
        warnings.append("Hardstyle bass lane is empty: tune and audition the kick tail first.")
    return {
        "path": str(path), "bars": bars, "bpm": project_bpm,
        "key": f"{name} {mode}", "seconds": checked.length,
        "tracks": receipts, "warnings": warnings,
        "progression": [vars(chord) for chord in progression] if progression else None,
        "voice_leading": voice_leading,
        "sections": layout,
        "import": "Use File > Import > MIDI in a new FL project; create one channel per track.",
    }
