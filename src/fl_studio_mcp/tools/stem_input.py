"""Create a fixed-gain, sample-aligned input for local stem separation."""

from __future__ import annotations

import math
import os
import sys
import tempfile
import wave
from array import array
from pathlib import Path

from fl_studio_mcp.tools.media_publish import publish_media_file
from fl_studio_mcp.tools.stem_separation import RATE, _pcm, _samples, _sha256


def _db(peak):
    return round(20 * math.log10(peak / 32768), 3) if peak else None


def prepare_stem_input(source: str, output: str, input_gain_db: float = -6.0) -> dict:
    """Make a new PCM16 copy with explicit attenuation and identical frames.

    Use this exact prepared file for both stem separation and subtraction.
    Does not normalize, repair clipped input, move audio, or run any model.
    """
    if type(input_gain_db) not in (int, float) or not -24 <= input_gain_db < 0:
        raise ValueError("Choose explicit attenuation from -24 dB to below 0 dB")
    source_path = Path(source).expanduser().resolve(strict=True)
    p = Path(output).expanduser()
    if p.suffix.casefold() != ".wav":
        raise ValueError("Use a new WAV destination")
    dest = p.parent.resolve(strict=True) / p.name
    if os.path.lexists(dest):
        raise FileExistsError(f"Output already exists: {dest}")
    gain = 10 ** (input_gain_db / 20)
    original_peak = prepared_peak = 0
    with tempfile.TemporaryDirectory(prefix=".flmcp-stem-input-", dir=dest.parent) as folder:
        stage = Path(folder) / "prepared.wav"
        with _pcm(source_path) as src, wave.open(str(stage), "wb") as out:
            original_sha256 = _sha256(source_path)
            channels, frames = src.getnchannels(), src.getnframes()
            out.setparams((channels, 2, RATE, frames, "NONE", "not compressed"))
            for start in range(0, frames, 65536):
                count = min(65536, frames - start)
                before = _samples(src.readframes(count))
                if len(before) != count * channels:
                    raise ValueError("Source PCM data is incomplete")
                after = array("h", (round(x * gain) for x in before))
                original_peak = max(original_peak, max(map(abs, before)))
                prepared_peak = max(prepared_peak, max(map(abs, after)))
                if sys.byteorder == "big":
                    after.byteswap()
                out.writeframesraw(after.tobytes())
        if original_peak == 0 or prepared_peak == 0:
            raise ValueError("Separation input has no nonzero samples after attenuation")
        if _sha256(source_path) != original_sha256:
            raise ValueError("Source changed while preparing attenuation")
        with _pcm(stage) as result:
            if result.getnframes() != frames or result.getnchannels() != channels:
                raise RuntimeError("Prepared WAV geometry changed")
        prepared_sha256 = _sha256(stage)
        publish_media_file(stage, dest)
    return {
        "output": str(dest), "source_sha256": original_sha256,
        "prepared_sha256": prepared_sha256, "input_gain_db": input_gain_db,
        "frames": frames, "channels": channels, "sample_rate": RATE,
        "input_sample_peak_dbfs": _db(original_peak),
        "output_sample_peak_dbfs": _db(prepared_peak),
        "input_reached_pcm_limit": original_peak >= 32767,
        "next": "Separate the prepared WAV and use it as the aligned subtraction reference. "
                "Attenuation cannot recover existing clipping or guarantee model headroom.",
    }
