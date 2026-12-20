"""Read-only stem transcription and explicitly reviewed, non-destructive MIDI export."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import mido

from fl_studio_mcp.tools.audio import probe
from fl_studio_mcp.tools.media_publish import publish_media_bundle, publish_media_file
from fl_studio_mcp.tools.stem_separation import _publish_no_replace, _sha256

MODEL_NAME = "nmp.onnx"
MODEL_HASH = "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec"
VERSION = "0.4.0"
MAX_SEC = 90
MAX_JSON = 1_000_000
PPQ = 960


@dataclass(frozen=True)
class ReviewedStemNote:
    start_seconds: float
    end_seconds: float
    midi: int
    velocity: int = 85


def _arrangement_source(path: str) -> tuple[Path, float, str]:
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file() or p.stat().st_size > 40_000_000:
        raise ValueError("Use a bounded regular PCM WAV from one isolated part")
    info = probe(str(p))
    audio = info["audio"]
    duration = float(info["format"]["duration"])
    if (
        info["format"]["format_name"] != "wav"
        or audio["codec_name"] not in {"pcm_s16le", "pcm_s24le", "pcm_f32le", "pcm_s32le"}
        or audio["channels"] not in (1, 2) or not 0.2 <= duration <= MAX_SEC
        or not 22050 <= int(audio["sample_rate"]) <= 96000
    ):
        raise ValueError("Use a 0.2–90 second mono or stereo PCM WAV at 22.05–96 kHz")
    return Path(info["path"]), duration, info["sha256"]


def _config() -> tuple[Path, Path]:
    exe = Path(os.environ.get("FL_MCP_PITCH_PYTHON", ""))
    weights = Path(os.environ.get("FL_MCP_PITCH_MODEL_DIR", "")) / MODEL_NAME
    if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
        raise RuntimeError("Set FL_MCP_PITCH_PYTHON to the approved model environment")
    if (
        not weights.is_absolute() or not weights.is_file()
        or weights.is_symlink() or weights.stat().st_size != 230_444
    ):
        raise RuntimeError("Set FL_MCP_PITCH_MODEL_DIR to the pinned Basic Pitch model folder")
    return exe, weights


def _validate(raw: object, duration: float) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 2048:
        raise ValueError("Invalid note candidate count")
    ordered = []
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("Malformed note candidate")
        start, end, pitch = row["start"], row["end"], row["midi"]
        strength, bends = row["strength"], row["bend_bins"]
        if (
            not all(type(v) in (int, float) and math.isfinite(v) for v in (start, end, strength))
            or not 0 <= start < end <= duration + .035 or not 0 <= strength <= 1
            or type(pitch) is not int or not 0 <= pitch <= 127
            or not isinstance(bends, list) or len(bends) > 8000
            or any(type(b) is not int or abs(b) > 48 for b in bends)
        ):
            raise ValueError("Unusable note result; no preview was saved")
        # The model can quantize the final frame about one hop beyond the WAV.
        end = min(end, duration)
        if end <= start:
            continue
        ordered.append({
            "start_seconds": round(start, 6), "end_seconds": round(end, 6),
            "midi": pitch, "activation": round(strength, 5), "bend_bins": bends,
        })
    ordered.sort(key=lambda e: (e["start_seconds"], e["midi"], e["end_seconds"]))
    return [{"id": i + 1, **note} for i, note in enumerate(ordered)]


def draft_stem_notes(
    source: str, output_directory: str, minimum_midi: int = 24, maximum_midi: int = 96,
    minimum_note_ms: int = 110, onset_threshold: float = .5, frame_threshold: float = .3,
) -> dict:
    """Draft pitch/timing candidates from isolated audio; never automatic MIDI or FL changes."""
    if (
        not 21 <= minimum_midi < maximum_midi <= 108 or not 50 <= minimum_note_ms <= 500
        or not .15 <= onset_threshold <= .9 or not .15 <= frame_threshold <= .9
    ):
        raise ValueError("Use a meaningful register, thresholds from .15 to .9 and 50–500 ms")
    src, duration, digest = _arrangement_source(source)
    exe, model = _config()
    dest = Path(output_directory).expanduser()
    if dest.name in ("", ".", ".."):
        raise ValueError("Use a new output directory")
    dest = dest.parent.resolve(strict=True) / dest.name
    if os.path.lexists(dest):
        raise FileExistsError(f"Destination exists: {dest}")
    params = {
        "minimum_frequency": 440 * 2 ** ((minimum_midi - .5 - 69) / 12),
        "maximum_frequency": 440 * 2 ** ((maximum_midi + .5 - 69) / 12),
        "minimum_note_length": minimum_note_ms, "onset_threshold": onset_threshold,
        "frame_threshold": frame_threshold,
    }
    with tempfile.TemporaryDirectory(prefix=".stem-notes-", dir=dest.parent) as root:
        work = Path(root)
        wav, weights, raw = work / "source.wav", work / MODEL_NAME, work / "raw.json"
        stage = work / "publish"
        stage.mkdir()
        for a, b in ((src, wav), (model, weights)):
            shutil.copyfile(a, b)
        if _sha256(wav) != digest or _sha256(weights) != MODEL_HASH:
            raise ValueError("Source changed or the pinned model checksum differs")
        p = subprocess.run(
            [str(exe), "-I", str(Path(__file__).with_name("_pitch_worker.py")),
             str(weights), str(wav), str(raw), json.dumps(params, allow_nan=False)],
            stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=180,
        )
        if p.returncode or not raw.is_file() or raw.stat().st_size > MAX_JSON:
            raise RuntimeError("Pitch worker failed or returned an invalid candidate file")
        notes = _validate(json.loads(raw.read_text(encoding="utf-8")), duration)
        if _sha256(src) != digest:
            raise ValueError("Source changed during inference")
        result = {
            "schema": "fl-mcp-stem-note-draft-v1", "source_sha256": digest,
            "model_sha256": MODEL_HASH, "runtime": f"basic-pitch=={VERSION}",
            "source_seconds": duration, "params": params, "note_count": len(notes), "notes": notes,
            "review_required": True,
            "limits": "Activation is not confidence. Check octaves, repeats, timings, and bends. "
            "Sparse sub-bass and overlapping stems are especially error prone.",
        }
        (stage / "stem-note-draft.json").write_text(
            json.dumps(result, allow_nan=False) + "\n", encoding="utf-8",
        )
        publish_media_bundle(stage, dest, "stem-note-draft.json", _publish_no_replace)
    summary = {k: v for k, v in result.items() if k != "notes"}
    return {"path": str(dest / "stem-note-draft.json"), **summary,
            "first_candidates": [{k: v for k, v in note.items() if k != "bend_bins"}
                                 for note in notes[:8]]}


def export_reviewed_stem_midi(
    source: str, expected_source_sha256: str, notes: list[ReviewedStemNote],
    output: str, project_bpm: float,
) -> dict:
    """Write only supplied reviewed notes; keeps the original audio-relative timing."""
    if not 40 <= project_bpm <= 240 or not 1 <= len(notes) <= 2048:
        raise ValueError("Set a verified project BPM and supply 1–2048 reviewed notes")
    src, duration, digest = _arrangement_source(source)
    if digest != expected_source_sha256:
        raise ValueError("Reviewed notes refer to a different source revision")
    path = Path(output).expanduser()
    if path.suffix.lower() != ".mid":
        raise ValueError("Choose a new FL-compatible .mid destination")
    path = path.parent.resolve(strict=True) / path.name
    if os.path.lexists(path):
        raise FileExistsError(f"Destination exists: {path}")
    tempo = mido.bpm2tempo(project_bpm)
    scale = PPQ * 1_000_000 / tempo
    terminal = round(duration * scale)
    pitched: dict[int, list[tuple[int, int]]] = {}
    events = []
    for n in notes:
        if (
            not 0 <= n.start_seconds < n.end_seconds <= duration or not 0 <= n.midi <= 127
            or not 1 <= n.velocity <= 127
        ):
            raise ValueError("Reviewed note is outside the source duration or MIDI range")
        begin, end = (round(t * scale) for t in (n.start_seconds, n.end_seconds))
        if end <= begin:
            raise ValueError("Reviewed note is shorter than one MIDI tick")
        pitched.setdefault(n.midi, []).append((begin, end))
        events.extend([(begin, 1, n.midi, n.velocity), (end, 0, n.midi, 0)])
    for windows in pitched.values():
        ordered = sorted(windows)
        if any(next_on < previous_off for (_, previous_off), (next_on, _) in
               zip(ordered, ordered[1:])):
            raise ValueError("Review overlapping notes with the same pitch before export")
    midi = mido.MidiFile(type=0, ticks_per_beat=PPQ)
    track = midi.add_track("Reviewed Stem Notes")
    track.append(mido.MetaMessage("set_tempo", tempo=tempo))
    before = 0
    for tick, enabled, pitch, velocity in sorted(events):
        track.append(mido.Message("note_on" if enabled else "note_off", note=pitch,
                                  velocity=velocity, time=tick - before))
        before = tick
    track.append(mido.MetaMessage("end_of_track", time=terminal - before))
    with tempfile.TemporaryDirectory(prefix=".reviewed-midi-", dir=path.parent) as root:
        stage = Path(root) / "reviewed.mid"
        midi.save(stage)
        checked = mido.MidiFile(stage)
        if sum(m.time for m in checked.tracks[0]) != terminal or _sha256(src) != digest:
            raise RuntimeError("Source changed or MIDI readback failed; nothing was written")
        publish_media_file(stage, path)
    return {"path": str(path), "source_sha256": digest, "notes": len(notes),
            "bpm": project_bpm, "length_seconds": checked.length,
            "limits": "No pitch bends or quantization applied. Import into a new FL project."}


def list_stem_note_candidates(
    draft_path: str, expected_source_sha256: str, offset: int = 0, limit: int = 24,
) -> dict:
    """Page through candidate timing/pitch without loading a large contour list into chat."""
    if not 0 <= offset <= 2048 or not 1 <= limit <= 48:
        raise ValueError("Choose a limit of 1–48 and a valid offset")
    path = Path(draft_path).expanduser()
    if (
        path.name != "stem-note-draft.json" or path.is_symlink() or not path.is_file()
        or path.stat().st_size > MAX_JSON * 2
    ):
        raise ValueError("Open a bounded stem-note draft saved by this tool")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(doc, dict) or doc.get("schema") != "fl-mcp-stem-note-draft-v1"
        or doc.get("source_sha256") != expected_source_sha256 or not doc.get("review_required")
        or not isinstance(doc.get("notes"), list) or len(doc["notes"]) > 2048
    ):
        raise ValueError("Invalid draft or wrong source revision")
    next_offset = offset + limit
    fields = ("id", "start_seconds", "end_seconds", "midi", "activation")
    rows = []
    for note in doc["notes"][offset:next_offset]:
        if not isinstance(note, dict) or any(
            type(note.get(key)) not in (int, float) or not math.isfinite(note[key])
            for key in fields
        ):
            raise ValueError("Invalid note draft candidate")
        rows.append({key: note[key] for key in fields})
    return {"source_sha256": expected_source_sha256, "offset": offset, "notes": rows,
            "total": len(doc["notes"]), "review_required": True,
            "next_offset": next_offset if next_offset < len(doc["notes"]) else None}
