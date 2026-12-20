"""Copy-only project checkpoints, sample-aligned stem preparation and checks."""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path

from fl_studio_mcp.tools.audio import measure, prepare_phrase, probe, run, timing_plan


def _digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _flp(path: str) -> Path:
    p = Path(path).expanduser().resolve(strict=True)
    if p.suffix.lower() != ".flp" or not p.is_file():
        raise ValueError("Expected a saved .flp file")
    with p.open("rb") as file:
        header = file.read(22)
        if (
            len(header) != 22
            or header[:8] != b"FLhd\x06\x00\x00\x00"
            or header[14:18] != b"FLdt"
            or int.from_bytes(header[18:22], "little") + 22 != p.stat().st_size
        ):
            raise ValueError("Missing or inconsistent FLP chunks")
    return p


def checkpoint(project: str, output: str, expected_sha256: str | None = None) -> dict:
    """Copy a saved FLP to a new sibling/project file. Never copy external media implicitly."""
    source = _flp(project)
    dest = Path(output).expanduser().absolute()
    if dest.suffix.lower() != ".flp":
        raise ValueError("Choose a new .flp destination")
    original = _digest(source)
    if expected_sha256 is not None and expected_sha256 != original:
        raise ValueError("Saved project differs from the expected revision")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "checkpoint.flp"
        shutil.copyfile(source, staged)
        if _digest(staged) != original or _digest(source) != original:
            raise RuntimeError("Source changed while copying; no checkpoint committed")
        try:
            os.link(staged, dest)  # Atomic no-replace where supported.
        except OSError as error:
            if error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM):
                raise
            # ExFAT and similar transports: reserve exclusively, then write/verify.
            # A killed process can leave an incomplete file; never report it as a receipt.
            with dest.open("xb") as output:
                try:
                    with staged.open("rb") as input_file:
                        shutil.copyfileobj(input_file, output)
                    output.flush()
                    os.fsync(output.fileno())
                    if _digest(dest) != original:
                        raise RuntimeError("Checkpoint copy failed verification")
                except BaseException:
                    dest.unlink()
                    raise
    return {
        "checkpoint": str(dest),
        "sha256": original,
        "bytes": dest.stat().st_size,
        "scope": "Saved FLP only; no unsaved edits, plugin installations, or external media.",
    }


def prepare_stem_kit(
    stems: dict[str, str],
    output_directory: str,
    source_bpm: float,
    target_bpm: float,
    start_seconds: float,
    bars: int = 8,
    playlist_bar: int = 1,
    sample_rate: int = 48000,
) -> dict:
    """Prepare a shared tempo-matched phrase from isolated stems for manual FL import."""
    plan = timing_plan(source_bpm, target_bpm, bars)
    if not 20 <= source_bpm <= 400 or not 20 <= target_bpm <= 400 or not 1 <= bars <= 64:
        raise ValueError("Use 20–400 BPM and 1–64 bars")
    if not 2 <= len(stems) <= 8 or not 1 <= playlist_bar <= 999:
        raise ValueError("Use 2–8 named stems and a positive Playlist bar")
    names = list(stems)
    if not all(re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) for name in names) or any(
        name in {"con", "prn", "aux", "nul"} for name in names
    ):
        raise ValueError("Use lowercase stem names like vocals, drums, bass, other")
    frames = round(plan["target_seconds"] * sample_rate)
    root = Path(output_directory).expanduser().absolute()
    # An exclusive mkdir reserves the destination; the manifest is the ready receipt.
    root.mkdir()
    artifacts = []
    try:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            for track, (name, source) in enumerate(stems.items(), 1):
                interim = str(Path(tmp) / f"{name}.wav")
                phrase = prepare_phrase(
                    source, interim, source_bpm, target_bpm, start_seconds, bars, sample_rate
                )
                if not phrase["timing_pass"]:
                    raise ValueError(f"{name}: unstabilized stretch misses target duration")
                prepared = root / f"{name}.wav"
                run(
                    "ffmpeg",
                    [
                        "-v",
                        "error",
                        "-n",
                        "-i",
                        interim,
                        "-af",
                        f"apad=whole_len={frames},atrim=end_sample={frames}",
                        "-c:a",
                        "pcm_s24le",
                        str(prepared),
                    ],
                )
                actual = probe(str(prepared))
                audio = actual["audio"]
                if (
                    int(audio["sample_rate"]) != sample_rate
                    or int(audio["duration_ts"]) != frames
                    or audio["time_base"] != f"1/{sample_rate}"
                ):
                    raise RuntimeError(f"{name}: exact output frame count could not be verified")
                artifacts.append(
                    {
                        "asset": prepared.name,
                        "track": track,
                        "start_bar": playlist_bar,
                        "source_sha256": phrase["source"]["sha256"],
                        "sha256": actual["sha256"],
                    }
                )
        manifest = {
            "schema": "fl-mcp.stem-kit.v1",
            "sample_rate": sample_rate,
            "frames": frames,
            "phrase": plan,
            "clips": artifacts,
            "source_start_seconds": start_seconds,
            "placement": "Manual: import each WAV to its assigned track at the same start bar.",
            "limits": "Equal output frames, not proof of phase or audible alignment.",
        }
        with (root / "playlist-plan.json").open("x") as handle:
            json.dump(manifest, handle, indent=2, allow_nan=False)
    except BaseException:
        for name in [*(f"{name}.wav" for name in names), "playlist-plan.json"]:
            (root / name).unlink(missing_ok=True)
        root.rmdir()
        raise
    return {"directory": str(root), **manifest}


def compare_reference(mix: str, reference: str) -> dict:
    """Measure loudness, true peak and dynamics deltas; never change either mix."""
    a, b = measure(mix), measure(reference)
    keys = ("integrated_lufs", "true_peak_dbtp", "loudness_range_lu")
    if not all(math.isfinite(r[k]) for r in (a, b) for k in keys):
        raise ValueError("Both files must have finite levels and usable audio")
    return {
        "mix_sha256": a["file"]["sha256"],
        "reference_sha256": b["file"]["sha256"],
        "mix": {k: a[k] for k in keys},
        "reference": {k: b[k] for k in keys},
        "mix_minus_reference": {k: round(a[k] - b[k], 2) for k in keys},
        "limits": "File measurements only; compare similar sections at matched listening levels.",
    }


def check_stem_reconstruction(reference: str, stems: list[str]) -> dict:
    """Measure the null residual of a reference versus the unnormalized stem sum."""
    if not 2 <= len(stems) <= 8:
        raise ValueError("Provide two to eight aligned WAV stems")
    reports = [probe(x) for x in [reference, *stems]]
    if len({r["path"] for r in reports}) != len(reports):
        raise ValueError("Use distinct files for the reference and all stems")
    geometries = []
    for r in reports:
        a = r["audio"]
        rate = int(a["sample_rate"])
        if (
            Path(r["path"]).suffix.lower() != ".wav"
            or r["format"]["format_name"] != "wav"
            or not a["codec_name"].startswith("pcm_")
            or a["time_base"] != f"1/{rate}"
            or int(a["channels"]) not in (1, 2)
        ):
            raise ValueError("Use same-format mono or stereo PCM WAVs with exact sample clocks")
        geometries.append(
            (
                rate,
                a["channels"],
                a["channel_layout"] if "channel_layout" in a else None,
                int(a["duration_ts"]),
            )
        )
    if len(set(geometries)) != 1 or geometries[0][-1] <= 0:
        raise ValueError("Use WAVs with identical sample rate, channel layout, and frame count")

    def stats_log(log):
        def level(metric):
            matches = re.findall(rf"{metric}: (-?inf|[-+.0-9]+)", log)
            if not matches:
                raise RuntimeError("FFmpeg did not report the expected overall level")
            value = float(matches[-1])
            return value if math.isfinite(value) else None

        return level("RMS level dB"), level("Peak level dB")

    measure_filter = "astats=measure_perchannel=none:measure_overall=RMS_level+Peak_level"
    ref_rms, _ = stats_log(
        run(
            "ffmpeg",
            [
                "-hide_banner",
                "-nostats",
                "-xerror",
                "-i",
                reports[0]["path"],
                "-af",
                measure_filter,
                "-f",
                "null",
                "-",
            ],
        ).stderr
    )
    if ref_rms is None:
        raise ValueError("A silent reference cannot qualify stem reconstruction")
    args = [arg for r in reports for arg in ("-i", r["path"])]
    stem_inputs = "".join(f"[{idx}:a]" for idx in range(1, len(reports)))
    graph = (
        f"{stem_inputs}amix=inputs={len(stems)}:normalize=0[sum];"
        "[sum]volume=-1[negative];"
        f"[0:a][negative]amix=inputs=2:normalize=0,{measure_filter}[residual]"
    )
    residual_rms, residual_peak = stats_log(
        run(
            "ffmpeg",
            [
                "-hide_banner",
                "-nostats",
                "-xerror",
                *args,
                "-filter_complex",
                graph,
                "-map",
                "[residual]",
                "-f",
                "null",
                "-",
            ],
        ).stderr
    )
    return {
        "reference_sha256": reports[0]["sha256"],
        "stem_sha256": [r["sha256"] for r in reports[1:]],
        "frames": geometries[0][-1],
        "sample_rate": geometries[0][0],
        "reference_rms_dbfs": ref_rms,
        "residual_rms_dbfs": residual_rms,
        "residual_peak_dbfs": residual_peak,
        "exact_null": residual_peak is None,
        "signal_to_residual_db": None if residual_rms is None else ref_rms - residual_rms,
        "limits": "Null residual has null levels; an exact sum does not prove clean isolation.",
    }


def register_remix_tools(mcp):
    from fl_studio_mcp.tools.bass_evidence import bass_window_evidence
    from fl_studio_mcp.tools.clip_fidelity import verify_neutral_clip_render
    from fl_studio_mcp.tools.parallel_return import verify_parallel_return
    from fl_studio_mcp.tools.stem_audition import audition_stem_replacement, score_stem_isolation
    from fl_studio_mcp.tools.stem_notes import (
        draft_stem_notes,
        export_reviewed_stem_midi,
        list_stem_note_candidates,
    )

    mcp.tool(name="fl_verify_neutral_clip_render")(verify_neutral_clip_render)
    mcp.tool(name="fl_bass_window_evidence")(bass_window_evidence)
    mcp.tool(name="fl_draft_stem_notes")(draft_stem_notes)
    mcp.tool(name="fl_export_reviewed_stem_midi")(export_reviewed_stem_midi)
    mcp.tool(name="fl_list_stem_note_candidates")(list_stem_note_candidates)
    mcp.tool(name="fl_audition_stem_replacement")(audition_stem_replacement)
    mcp.tool(name="fl_score_stem_isolation")(score_stem_isolation)
    mcp.tool(name="fl_verify_parallel_return")(verify_parallel_return)
    mcp.tool(name="fl_checkpoint_project")(checkpoint)
    mcp.tool(name="fl_prepare_stem_kit")(prepare_stem_kit)
    mcp.tool(name="fl_compare_mix_reference")(compare_reference)
    mcp.tool(name="fl_check_stem_reconstruction")(check_stem_reconstruction)
