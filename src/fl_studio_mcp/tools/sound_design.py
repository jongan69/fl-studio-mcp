"""Bounded offline audition: sample → saw ring modulation → convolution → blend."""

from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path

from fl_studio_mcp.tools.audio import measure, probe, run
from fl_studio_mcp.tools.stem_separation import _sha256


def preview_sound_chain(
    source: str,
    impulse_response: str,
    output_directory: str,
    carrier_hz: float | None = None,
    wet_mix: float = 0.35,
    seconds: float = 4,
    start_seconds: float = 0,
    carrier_wav: str | None = None,
) -> dict:
    """Render dry, ring-mod, and convolution blend previews of the same excerpt.

    This DSP sketch uses the supplied impulse response, not a VST or FL preset.
    Supply a sample-aligned WAV carrier (e.g. a rendered FL synth), or choose
    an internal fixed saw frequency (default 110 Hz if neither is specified).
    All source paths are read-only and the new output folder must not exist.
    """
    if carrier_wav is not None and carrier_hz is not None:
        raise ValueError("Choose a rendered carrier or a fixed saw frequency, not both")
    if carrier_wav is None and carrier_hz is None:
        carrier_hz = 110
    if not (
        (carrier_hz is None or 25 <= carrier_hz <= 1800)
        and 0 <= wet_mix <= 1
        and 0.25 <= seconds <= 8
        and math.isfinite(start_seconds)
        and start_seconds >= 0
    ):
        raise ValueError("Use 25–1800 Hz, wet mix 0–1, and an excerpt of 0.25–8 seconds")
    dry, impulse = probe(source), probe(impulse_response)
    if any(x["audio"]["channels"] not in (1, 2) for x in (dry, impulse)):
        raise ValueError("Use mono or stereo inputs")
    external = probe(carrier_wav) if carrier_wav is not None else None
    if external is not None:
        def geometry(info):
            a = info["audio"]
            rate = int(a["sample_rate"])
            if (info["format"]["format_name"] != "wav" or rate not in (44100, 48000)
                    or a["channels"] not in (1, 2) or a["time_base"] != f"1/{rate}"
                    or a["codec_name"] not in {"pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le"}):
                raise ValueError("Use rendered 44.1/48 kHz mono/stereo PCM WAV sources")
            return rate, int(a["duration_ts"])

        if geometry(dry) != geometry(external) or dry["sha256"] == external["sha256"]:
            raise ValueError("Texture and carrier must be distinct, sample-aligned WAV bounces")
    duration = float(dry["format"]["duration"])
    tail = float(impulse["format"]["duration"])
    if not math.isfinite(duration) or start_seconds + seconds > duration + 1e-5:
        raise ValueError("Excerpt extends beyond the input")
    if not 0.005 <= tail <= 2:
        raise ValueError("Use an impulse response between 5 ms and 2 seconds")
    rate = 48000
    frames = round((seconds + tail) * rate)
    fmt = f"aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts=stereo"
    if external is None:
        n = min(16, int(22000 / carrier_hz))
        # Harmonic synthesis, not a discontinuous sampled saw.
        terms = "+".join(f"sin(2*PI*{carrier_hz * i:.10g}*t)/{i}" for i in range(1, n + 1))
        wave = f"({terms})/{sum(1 / i for i in range(1, n + 1)):.10g}"
        carrier_args = ["-f", "lavfi", "-i", f"aevalsrc={wave}:s={rate}:d={seconds:.8g}"]
        carrier_filter = f"[2:a]{fmt}[carrier];"
    else:
        carrier_args = ["-i", external["path"]]
        carrier_filter = (f"[2:a]atrim=start={start_seconds:.8g}:duration={seconds:.8g},"
                          f"asetpts=PTS-STARTPTS,{fmt}[carrier];")
    length = f"apad=whole_len={frames},atrim=end_sample={frames}"
    graph = (
        f"[0:a]atrim=start={start_seconds:.8g}:duration={seconds:.8g},"
        f"asetpts=PTS-STARTPTS,{fmt},volume=0.45,asplit[d0][r0];"
        f"[d0]{length}[dry];{carrier_filter}[r0][carrier]amultiply,"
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
                *carrier_args,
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
            inputs = [dry, impulse] + ([external] if external is not None else [])
            if any(_sha256(Path(item["path"])) != item["sha256"] for item in inputs):
                raise ValueError("A source audio file changed while rendering the preview")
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
            "carrier_kind": "aligned_wav" if external is not None else "fixed_saw",
            "carrier_sha256": external["sha256"] if external is not None else None,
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
