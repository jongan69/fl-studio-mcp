"""Bounded offline audition: sample → saw ring modulation → convolution → blend."""

from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path

from fl_studio_mcp.tools.audio import measure, probe, run


def preview_sound_chain(
    source: str,
    impulse_response: str,
    output_directory: str,
    carrier_hz: float = 110,
    wet_mix: float = 0.35,
    seconds: float = 4,
    start_seconds: float = 0,
) -> dict:
    """Render dry, ring-mod, and convolution blend previews of the same excerpt.

    This DSP sketch uses the supplied impulse response, not a VST or FL preset.
    All source paths are read-only and the new output folder must not exist.
    """
    if not (
        25 <= carrier_hz <= 1800
        and 0 <= wet_mix <= 1
        and 0.25 <= seconds <= 8
        and math.isfinite(start_seconds)
        and start_seconds >= 0
    ):
        raise ValueError("Use 25–1800 Hz, wet mix 0–1, and an excerpt of 0.25–8 seconds")
    dry, impulse = probe(source), probe(impulse_response)
    if any(x["audio"]["channels"] not in (1, 2) for x in (dry, impulse)):
        raise ValueError("Use mono or stereo inputs")
    duration = float(dry["format"]["duration"])
    tail = float(impulse["format"]["duration"])
    if not math.isfinite(duration) or start_seconds + seconds > duration + 1e-5:
        raise ValueError("Excerpt extends beyond the input")
    if not 0.005 <= tail <= 2:
        raise ValueError("Use an impulse response between 5 ms and 2 seconds")
    rate = 48000
    frames = round((seconds + tail) * rate)
    n = min(16, int(22000 / carrier_hz))
    # Harmonic synthesis, not a discontinuous sampled saw. Keep fixed headroom
    # and let the artist decide what sounds better; no auto-mastering.
    terms = "+".join(f"sin(2*PI*{carrier_hz * i:.10g}*t)/{i}" for i in range(1, n + 1))
    wave = f"({terms})/{sum(1 / i for i in range(1, n + 1)):.10g}"
    fmt = f"aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts=stereo"
    length = f"apad=whole_len={frames},atrim=end_sample={frames}"
    graph = (
        f"[0:a]atrim=start={start_seconds:.8g}:duration={seconds:.8g},"
        f"asetpts=PTS-STARTPTS,{fmt},volume=0.45,asplit[d0][r0];"
        f"[d0]{length}[dry];[2:a]{fmt}[saw];[r0][saw]amultiply,"
        f"{length},asplit=3[ring][to_ir][local];[1:a]{fmt}[imp];"
        f"[to_ir][imp]afir=dry=1:wet=1:gtype=none:irnorm=-1:maxir=2[reverb];"
        f"[local]volume={1 - wet_mix:.9g}[near];[reverb]volume={wet_mix:.9g}[far];"
        f"[near][far]amix=inputs=2:normalize=0,{length}[fx]"
    )
    destination = Path(output_directory).expanduser().absolute()
    destination.mkdir()
    labels = ("dry", "ring", "fx")
    names = ("01-dry.wav", "02-ring-mod.wav", "03-convolution-blend.wav")
    try:
        with tempfile.TemporaryDirectory(dir=destination) as tmp:
            stage = Path(tmp)
            args = [
                "-v",
                "error",
                "-xerror",
                "-n",
                "-i",
                dry["path"],
                "-i",
                impulse["path"],
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc={wave}:s={rate}:d={seconds:.8g}",
                "-filter_complex",
                graph,
            ]
            for label, name in zip(labels, names):
                args.extend(["-map", f"[{label}]", "-c:a", "pcm_f32le", str(stage / name)])
            run("ffmpeg", args)
            outputs = []
            for name in names:
                m = measure(str(stage / name))
                audio = m["file"]["audio"]
                if int(audio["duration_ts"]) != frames or not math.isfinite(m["true_peak_dbtp"]):
                    raise RuntimeError("Silent or wrong-length preview; no results were delivered")
                outputs.append(
                    {
                        "file": name,
                        "sha256": m["file"]["sha256"],
                        "integrated_lufs": (
                            m["integrated_lufs"] if math.isfinite(m["integrated_lufs"]) else None
                        ),
                        "true_peak_dbtp": m["true_peak_dbtp"],
                        "needs_headroom": m["true_peak_dbtp"] > -1,
                    }
                )
            for name in names:
                (stage / name).rename(destination / name)
        levels = [row["integrated_lufs"] for row in outputs]
        match_target = None
        if all(level is not None for level in levels):
            # Leave the renders unchanged. Suggest attenuation-only gains to match
            # the quietest measured stage and still keep every stage below -1 dBTP.
            match_target = min(
                min(levels),
                min(row["integrated_lufs"] - row["true_peak_dbtp"] - 1 for row in outputs),
            )
            for row in outputs:
                row["audition_gain_db"] = round(match_target - row["integrated_lufs"], 2)
        receipt = {
            "source_sha256": dry["sha256"],
            "impulse_sha256": impulse["sha256"],
            "start_seconds": start_seconds,
            "seconds": seconds,
            "carrier_hz": carrier_hz,
            "wet_mix": wet_mix,
            "sample_rate": rate,
            "frames": frames,
            "stages": outputs,
            "audition_target_lufs": match_target,
            "limits": "Offline sketches. Compare at matched levels; no live FL edit.",
        }
        with (destination / "sound-chain.json").open("x") as out:
            json.dump(receipt, out, indent=2, allow_nan=False)
    except BaseException:
        for name in (*names, "sound-chain.json"):
            (destination / name).unlink(missing_ok=True)
        destination.rmdir()
        raise
    return {"directory": str(destination), **receipt}
