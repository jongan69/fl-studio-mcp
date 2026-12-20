"""Audition a reversible stem subtraction and replacement in the original mix."""

from __future__ import annotations

import json
import math
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path

from fl_studio_mcp.tools.audio import measure, probe, run
from fl_studio_mcp.tools.media_publish import publish_media_bundle
from fl_studio_mcp.tools.stem_separation import _pcm, _publish_no_replace, _samples, _sha256


def _db(wanted: float, error: float) -> float | None:
    return round(10 * math.log10(wanted / error), 3) if wanted > 0 and error > 0 else None


def score_stem_isolation(mixture: str, reference_stem: str, estimated_stem: str) -> dict:
    """Compare a stem estimate to known ground truth, never to a model-generated reference."""
    paths = [Path(p).expanduser().resolve(strict=True)
             for p in (mixture, reference_stem, estimated_stem)]
    if len(set(paths)) != 3:
        raise ValueError("Use three separate aligned files: mixture, known stem and estimate")
    digests = [_sha256(p) for p in paths]
    # Streaming accumulators keep this usable without a scientific Python stack.
    sums, squares, cross = [0] * 3, [0] * 3, [0] * 2
    context = ExitStack()
    with context:
        mix, ref, estimate = [context.enter_context(_pcm(p)) for p in paths]
        frames, channels = ref.getnframes(), ref.getnchannels()
        if any(w.getnframes() != frames or w.getnchannels() != channels for w in (mix, estimate)):
            raise ValueError("Known reference and estimate must match the exact mixture geometry")
        for start in range(0, frames, 65536):
            count = min(frames - start, 65536)
            blocks = [_samples(w.readframes(count)) for w in (mix, ref, estimate)]
            if any(len(b) != count * channels for b in blocks):
                raise ValueError("Incomplete PCM WAV data")
            for i, block in enumerate(blocks):
                sums[i] += sum(block)
                squares[i] += sum(y * y for y in block)
            for i, k in enumerate((0, 2)):
                cross[i] += sum(a * b for a, b in zip(blocks[k], blocks[1], strict=True))
    if any(_sha256(p) != digest for p, digest in zip(paths, digests)):
        raise ValueError("An input changed during scoring")
    n = frames * channels
    ref_energy = squares[1] - sums[1] ** 2 / n
    if ref_energy <= 0:
        raise ValueError("Ground truth cannot be silent or DC-only")

    def score(k, dot):
        energy = squares[k] - sums[k] ** 2 / n
        centered_dot = dot - sums[1] * sums[k] / n
        projection = centered_dot ** 2 / ref_energy
        residual = max(0, energy - projection)
        exact = energy > 0 and residual <= max(1e-8, energy * 1e-14)
        return {"si_sdr_db": None if exact else _db(projection, residual),
                "exact_up_to_scale": exact,
                "fitted_reference_gain": round(centered_dot / ref_energy, 6),
                "aligned_snr_db": _db(squares[1], squares[k] + squares[1] - 2 * dot),
                "sample_exact": (squares[k] + squares[1] - 2 * dot) == 0}

    baseline, scored = (score(k, d) for k, d in zip((0, 2), cross))
    both = baseline["si_sdr_db"], scored["si_sdr_db"]
    return {
        "frames": frames, "channels": channels,
        "mixture_sha256": digests[0], "reference_sha256": digests[1], "estimate_sha256": digests[2],
        "unseparated": baseline, "estimate": scored,
        "si_sdr_improvement_db": round(both[1] - both[0], 3) if None not in both else None,
        "limits": "Known, sample-aligned ground truth required. Scores are not listening approval.",
    }


def _bake_ab(stage: Path, pair: list[dict], target: float, timing: tuple) -> list[dict]:
    listening = []
    for row, label in zip(pair, ("A-original", "B-replacement"), strict=True):
        name = f"listen-{label}.wav"
        # The common target reserves margin for the true-peak meter's display precision.
        gain = min(0.0, target - row["integrated_lufs"])
        run("ffmpeg", [
            "-v", "error", "-xerror", "-n", "-i", str(stage / row["file"]),
            "-af", f"volume={gain:.6f}dB", "-c:a", "pcm_f32le", str(stage / name),
        ])
        info = measure(str(stage / name))
        aud = info["file"]["audio"]
        result_timing = int(aud["sample_rate"]), int(aud["duration_ts"]), aud["channels"]
        loudness, peak = info["integrated_lufs"], info["true_peak_dbtp"]
        if (result_timing != timing or not math.isfinite(loudness)
                or abs(loudness - target) > 0.2 or not math.isfinite(peak) or peak > -1.0):
            raise ValueError(
                "Rendered A/B failed timing, matched loudness or true-peak verification. "
                "Use a longer audible passage or audition the unbaked previews."
            )
        listening.append({
            "file": name, "of": row["file"], "sha256": info["file"]["sha256"],
            "applied_gain_db": round(gain, 6), "integrated_lufs": loudness,
            "true_peak_dbtp": peak,
        })
    if abs(listening[0]["integrated_lufs"] - listening[1]["integrated_lufs"]) > 0.2:
        raise ValueError("Rendered A/B differs by more than 0.2 LU")
    return listening


def audition_stem_replacement(
    source: str,
    removed_stem: str,
    replacement: str,
    output_directory: str,
    replacement_gain_db: float = 0,
    bake_level_matched_ab: bool = False,
) -> dict:
    """Create original, removal-only and replacement mix WAVs of identically aligned inputs.

    Opt in to two additional attenuation-only A/B listening files. These are
    remeasured for matched loudness and true peak, without changing raw previews.
    """
    if not math.isfinite(replacement_gain_db) or not -24 <= replacement_gain_db <= 12:
        raise ValueError("Use a replacement gain from -24 to +12 dB")
    inputs = [probe(x) for x in (source, removed_stem, replacement)]
    if len({p["sha256"] for p in inputs}) != 3:
        raise ValueError("Supply distinct source, removal stem, and replacement signals")
    timing = []
    for item in inputs:
        audio = item["audio"]
        rate = int(audio["sample_rate"])
        count = int(audio["duration_ts"])
        ch = audio["channels"]
        if (
            item["format"]["format_name"] != "wav"
            or audio["codec_name"] not in {"pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le"}
            or rate not in (44100, 48000) or ch not in (1, 2) or not 0 < count <= rate * 300
            or audio["time_base"] != f"1/{rate}"
        ):
            raise ValueError("Use 44.1/48 kHz mono or stereo PCM WAVs, at most five minutes")
        timing.append((rate, count, ch))
    if len(set(timing)) != 1:
        raise ValueError("Render all inputs from the same start with identical frames and channels")
    rate, frames, ch = timing[0]
    out = Path(output_directory).expanduser()
    if out.name in ("", ".", ".."):
        raise ValueError("Name a new output directory")
    dest = out.parent.resolve(strict=True) / out.name
    if os.path.lexists(dest):
        raise FileExistsError(f"Output already exists: {dest}")
    names = ("01-original.wav", "02-removal-only.wav", "03-replacement.wav")
    with tempfile.TemporaryDirectory(prefix=".flmcp-audition-", dir=dest.parent) as work:
        stage = Path(work) / "audition"
        stage.mkdir()
        fmt = f"aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts="
        fmt += "mono" if ch == 1 else "stereo"
        graph = (
            f"[0:a]{fmt},asplit[original][mix];[1:a]{fmt},volume=-1[invert];"
            "[mix][invert]amix=inputs=2:normalize=0:duration=first,asplit[removed][bed];"
            f"[2:a]{fmt},volume={replacement_gain_db:.10g}dB[synth];"
            "[bed][synth]amix=inputs=2:normalize=0:duration=first[changed]"
        )
        args = ["-v", "error", "-xerror", "-n"]
        for item in inputs:
            args.extend(["-i", item["path"]])
        args.extend(["-filter_complex", graph])
        for label, name in zip(("original", "removed", "changed"), names):
            args.extend(["-map", f"[{label}]", "-c:a", "pcm_f32le", str(stage / name)])
        run("ffmpeg", args)
        outputs = []
        for name in names:
            info = measure(str(stage / name))
            aud = info["file"]["audio"]
            if (int(aud["duration_ts"]), aud["channels"]) != (frames, ch):
                raise RuntimeError("Audition duration or channel count changed")
            level, peak = info["integrated_lufs"], info["true_peak_dbtp"]
            outputs.append({"file": name, "sha256": info["file"]["sha256"],
                            "integrated_lufs": level if math.isfinite(level) else None,
                            "true_peak_dbtp": peak if math.isfinite(peak) else None})
        audible = [r for r in outputs
                   if r["integrated_lufs"] is not None and r["true_peak_dbtp"] is not None]
        ab = [outputs[i] for i in (0, 2) if outputs[i] in audible]
        target = (min(min(r["integrated_lufs"] for r in ab),
                      min(r["integrated_lufs"] - r["true_peak_dbtp"] - 1 for r in ab))
                  if len(ab) == 2 else None)
        for row in outputs:
            row["ab_playback_gain_db"] = (
                round(target - row["integrated_lufs"], 2)
                if target is not None and row in ab else None
            )
        listening = []
        listening_target = None
        if bake_level_matched_ab:
            if target is None:
                raise ValueError("Both A/B previews must have measurable loudness")
            listening_target = min(
                target, min(r["integrated_lufs"] - r["true_peak_dbtp"] - 1.1 for r in ab),
            )
            listening = _bake_ab(stage, ab, listening_target, (rate, frames, ch))
        if any(_sha256(Path(item["path"])) != item["sha256"] for item in inputs):
            raise ValueError("Source changed during audition")
        result = {
            "input_sha256": dict(zip(("source", "removed_stem", "replacement"),
                                      (r["sha256"] for r in inputs))),
            "replacement_gain_db": replacement_gain_db, "sample_rate": rate,
            "frames": frames, "files": outputs,
            "ab_target_lufs": target,
            "listening_ab": listening, "listening_target_lufs": listening_target,
            "limits": "Raw float previews are unchanged; listening copies use gain only. "
            "Subtraction can leave bleed or remove shared energy. Inspect removal-only first.",
        }
        (stage / "replacement-audition.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )
        publish_media_bundle(stage, dest, "replacement-audition.json", _publish_no_replace)
    return {"directory": str(dest), **result}
