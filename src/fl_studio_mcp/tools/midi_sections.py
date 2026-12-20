"""Extract exact, independently importable parts from a marked MIDI score."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
from pathlib import Path

import mido

from fl_studio_mcp.tools.media_publish import publish_media_bundle
from fl_studio_mcp.tools.stem_separation import _publish_no_replace

_MAX_SOURCE = 2 * 1024**2
_RECEIPT = "arrangement.json"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(p: Path) -> bytes:
    with p.open("rb") as f:
        data = f.read(_MAX_SOURCE + 1)
    if not 14 <= len(data) <= _MAX_SOURCE:
        raise ValueError("Use a marked MIDI file no larger than 2 MiB")
    return data


def _timed(track):
    tick = 0
    for msg in track:
        tick += msg.time
        yield tick, msg


def _conductor(track):
    tempo, meter, marks, terminal = [], [], [], []
    for tick, msg in _timed(track):
        if msg.type == "set_tempo":
            tempo.append((tick, msg))
        elif msg.type == "time_signature":
            meter.append((tick, msg))
        elif msg.type == "marker":
            label = msg.text
            if not (label and label.isprintable() and len(label) <= 80):
                raise ValueError("Use short printable marker labels")
            marks.append((tick, label))
        elif msg.type == "end_of_track":
            terminal.append(tick)
        elif msg.type != "track_name" or tick:
            raise ValueError("Unexpected MIDI conductor data; nothing was rewritten")
    if (len(tempo) != 1 or tempo[0][0] != 0 or tempo[0][1].tempo <= 0
            or len(meter) != 1 or meter[0][0] != 0
            or (meter[0][1].numerator, meter[0][1].denominator) != (4, 4)
            or len(terminal) != 1 or track[-1].type != "end_of_track"):
        raise ValueError("Use one fixed tempo, one 4/4 meter, and an explicit song length")
    return tempo[0][1], meter[0][1], marks, terminal[0]


def _note_track(track, terminal):
    names, notes, active, channels, endings = [], [], {}, set(), []
    for tick, msg in _timed(track):
        if msg.type == "track_name" and tick == 0:
            names.append(msg.name)
            continue
        if msg.type == "end_of_track":
            endings.append(tick)
            continue
        if msg.type not in ("note_on", "note_off"):
            raise ValueError("Section splitting does not silently discard MIDI controllers or patches")
        channels.add(msg.channel)
        key = (msg.channel, msg.note)
        if msg.type == "note_on" and msg.velocity:
            if key in active:
                raise ValueError("Overlapping same-pitch notes cannot be paired unambiguously")
            active[key] = (tick, msg)
        else:
            if key not in active:
                raise ValueError("Encountered a MIDI note-off without its note-on")
            start, onset = active.pop(key)
            if not start < tick <= terminal:
                raise ValueError("A MIDI note has zero length or extends outside the form")
            notes.append((start, tick, onset, msg))
    if (active or len(names) != 1 or not names[0] or not names[0].isprintable()
            or len(names[0]) > 80 or len(channels) > 1 or endings != [terminal]
            or track[-1].type != "end_of_track"):
        raise ValueError("Use one named part per track with complete notes and exact song length")
    return names[0], next(iter(channels), None), notes


def _key(note, offset=0):
    start, end, on, off = note
    return (start + offset, end + offset, on.channel, on.note, on.velocity,
            off.type, off.velocity)


def _encode_section(ppq, tempo, meter, labels, tracks, start, end):
    """Return exact rebased MIDI and a note-key summary for independent verification."""
    file = mido.MidiFile(type=1, ticks_per_beat=ppq)
    length = end - start
    setting = file.add_track("Tempo")
    setting.extend((tempo.copy(time=0), meter.copy(time=0)))
    previous = start
    for tick, label in labels:
        setting.append(mido.MetaMessage("marker", text=label, time=tick - previous))
        previous = tick
    setting.append(mido.MetaMessage("end_of_track", time=end - previous))
    expected = []
    for name, _, notes in tracks:
        dest = file.add_track(name)
        selected = [n for n in notes if start <= n[0] < end]
        events = []
        for onset, release, on, off in selected:
            if release > end:
                raise RuntimeError("An export boundary would cut a sustained note")
            events.extend(((onset, True, on.note, on), (release, False, on.note, off)))
        previous = start
        for tick, _, _, msg in sorted(events, key=lambda event: event[:3]):
            dest.append(msg.copy(time=tick - previous))
            previous = tick
        dest.append(mido.MetaMessage("end_of_track", time=end - previous))
        expected.append(sorted(_key(n) for n in selected))
    buf = io.BytesIO()
    file.save(file=buf)
    raw = buf.getvalue()
    observed = mido.MidiFile(file=io.BytesIO(raw))
    got_tempo, got_meter, got_marks, got_length = _conductor(observed.tracks[0])
    if (observed.ticks_per_beat != ppq or got_tempo != tempo or got_meter != meter
            or got_marks != [(tick - start, label) for tick, label in labels]
            or got_length != length):
        raise RuntimeError("Section MIDI tempo, markers or boundaries changed")
    read = [_note_track(t, length) for t in observed.tracks[1:]]
    if ([x[0] for x in read] != [x[0] for x in tracks]
            or [sorted(_key(n, start) for n in part[2]) for part in read] != expected):
        raise RuntimeError("Section MIDI note readback differs from the original")
    return raw, read


def export_marked_midi_sections(
    source: str,
    output_directory: str,
    merge_sustains: bool = True,
) -> dict:
    """Bundle exact, separately importable MIDI blocks and one-based FL Playlist bars.

    Supports note-only SMF type 1, fixed 4/4 and tempo, bar-aligned conductor
    markers, 1–8 parts. Boundaries straddled by sustained notes are grouped
    by default so notes are never chopped or retriggered. Does not open FL,
    set instruments, or create native FLP patterns.
    """
    p = Path(source).expanduser().resolve(strict=True)
    if p.suffix.lower() not in (".mid", ".midi") or not p.is_file():
        raise ValueError("Choose a saved .mid or .midi file")
    raw = _read(p)
    file = mido.MidiFile(file=io.BytesIO(raw))
    ppq = file.ticks_per_beat
    if not (file.type == 1 and 24 <= ppq <= 960 and 2 <= len(file.tracks) <= 9):
        raise ValueError("Use type-1 MIDI with a conductor and 1–8 named note parts")
    bar = 4 * ppq
    tempo, meter, markers, terminal = _conductor(file.tracks[0])
    ticks = [tick for tick, _ in markers]
    if (not 2 <= len(ticks) <= 24 or ticks[0] != 0 or sorted(set(ticks)) != ticks
            or any(tick % bar for tick in ticks) or terminal % bar or terminal <= ticks[-1]
            or terminal > 128 * bar):
        raise ValueError("Use 2–24 distinct bar-aligned markers spanning at most 128 bars")
    tracks = [_note_track(t, terminal) for t in file.tracks[1:]]
    names = [name.casefold() for name, _, _ in tracks]
    channels = [channel for _, channel, _ in tracks if channel is not None]
    all_notes = [n for _, _, notes in tracks for n in notes]
    if len(set(names)) != len(names) or len(set(channels)) != len(channels) or not all_notes:
        raise ValueError("Use distinct track names and per-track MIDI channels, with at least one note")
    joined = [
        {"bar": 1 + tick // bar, "label": label}
        for tick, label in markers[1:] if any(n[0] < tick < n[1] for n in all_notes)
    ]
    if joined and not merge_sustains:
        raise ValueError("Sustained notes cross marker bars; group them or revise the score")
    held = {bar * (j["bar"] - 1) for j in joined}
    edges = [t for t in ticks if t not in held] + [terminal]
    out = Path(output_directory).expanduser()
    if not out.name or out.name in (".", ".."):
        raise ValueError("Use a new named MIDI output folder")
    dest = out.parent.resolve(strict=True) / out.name
    if os.path.lexists(dest):
        raise FileExistsError("Section bundle output already exists")

    with tempfile.TemporaryDirectory(prefix=".fl-section-midi-", dir=dest.parent) as scratch:
        stage = Path(scratch) / "bundle"
        stage.mkdir()
        entries = []
        reconstructed = [[] for _ in tracks]
        for i, (start, end) in enumerate(zip(edges, edges[1:]), 1):
            labels = [(tick, label) for tick, label in markers if start <= tick < end]
            name = f"Section-{i:02d}.mid"
            data, observed = _encode_section(ppq, tempo, meter, labels, tracks, start, end)
            (stage / name).write_bytes(data)
            lane_counts = {part[0]: len(part[2]) for part in observed}
            for target, (_, _, notes) in zip(reconstructed, observed, strict=True):
                target.extend(_key(n, start) for n in notes)
            entries.append({
                "file": name, "sha256": _digest(data), "start_bar": 1 + start // bar,
                "bars": (end - start) // bar, "labels": [label for _, label in labels],
                "notes_by_track": lane_counts,
            })
        if (any(sorted(got) != sorted(_key(n) for n in part[2])
                for got, part in zip(reconstructed, tracks, strict=True)) or _read(p) != raw):
            raise ValueError("Source or reconstructed sectional note performance changed")
        result = {
            "schema": "fl-mcp-midi-sections-v1", "source_sha256": _digest(raw),
            "tempo_bpm": mido.tempo2bpm(tempo.tempo), "ppq": ppq, "meter": "4/4",
            "bars": terminal // bar, "total_notes": len(all_notes),
            "tracks": [{"name": name, "midi_channel": None if c is None else c + 1}
                       for name, c, _ in tracks],
            "sections": entries, "sustain_boundaries_grouped": joined,
            "exact_note_reconstruction": True, "native_placement_verified": False,
            "scope": "Import/placement instructions only. No FL project or patch assignments.",
        }
        (stage / _RECEIPT).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        publish_media_bundle(stage, dest, _RECEIPT, _publish_no_replace)
    return {"output_directory": str(dest), **result}
