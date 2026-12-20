import struct
import subprocess
import wave

import pytest

from fl_studio_mcp.tools.audio import run
from fl_studio_mcp.tools.sound_design import preview_sound_chain


def test_sound_lab_effects_are_distinct_and_reproducible(tmp_path):
    source, impulse = [tmp_path / f"{label}.wav" for label in ("source", "impulse")]
    run("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1", str(source)])
    with wave.open(str(impulse), "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        f.writeframes(struct.pack("<" + "h" * 4800, 18000, *([0] * 719), 6000, *([0] * 4079)))
    out = tmp_path / "audition"
    result = preview_sound_chain(str(source), str(impulse), str(out), seconds=0.5)
    assert result["frames"] == 28800
    assert all(s["audition_gain_db"] <= 0 for s in result["stages"])
    assert len({s["sha256"] for s in result["stages"]}) == 3
    roots = [out / x["file"] for x in result["stages"]]
    assert all(x.is_file() for x in roots)
    fixed = preview_sound_chain(
        str(source), str(impulse), str(tmp_path / "dryfx"), wet_mix=0, seconds=0.5
    )

    def pcm(path):
        data = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-"]
        )
        return struct.unpack("<" + "f" * (len(data) // 4), data)

    dryfx = [tmp_path / "dryfx" / x["file"] for x in fixed["stages"]]
    assert max(abs(x - y) for x, y in zip(pcm(dryfx[1]), pcm(dryfx[2]))) < 1e-7

    with wave.open(str(impulse), "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        f.writeframes(struct.pack("<" + "h" * 4800, *([0] * 2400), 18000, *([0] * 2399)))
    wet = preview_sound_chain(
        str(source), str(impulse), str(tmp_path / "wet"), wet_mix=1, seconds=0.5
    )
    wet_samples = pcm(tmp_path / "wet" / wet["stages"][2]["file"])
    first_audible = next(i for i, v in enumerate(wet_samples) if abs(v) > 1e-5)
    assert first_audible / 96000 == pytest.approx(0.05, abs=0.001)
    with pytest.raises(FileExistsError):
        preview_sound_chain(str(source), str(impulse), str(out), seconds=0.5)


def test_external_carrier_uses_aligned_waveform_and_rejects_ambiguous_inputs(tmp_path):
    source, carrier, impulse = [tmp_path / f"{n}.wav" for n in ("texture", "carrier", "ir")]
    for path, hz, duration in [(source, 440, 1.0), (carrier, 180, 1.0)]:
        run("ffmpeg", ["-v", "error", "-f", "lavfi", "-i",
                        f"sine=f={hz}:r=44100:d={duration}", str(path)])
    with wave.open(str(impulse), "wb") as w:
        w.setparams((1, 2, 44100, 0, "NONE", ""))
        w.writeframes(struct.pack("<h", 16000) + bytes(8820 - 2))
    out = tmp_path / "external"
    r = preview_sound_chain(str(source), str(impulse), str(out),
                            start_seconds=0.25, seconds=0.5, carrier_wav=str(carrier))
    assert r["carrier_kind"] == "aligned_wav" and r["carrier_hz"] is None
    assert r["carrier_sha256"] and r["frames"] == 28800
    with pytest.raises(ValueError, match="not both"):
        preview_sound_chain(str(source), str(impulse), str(tmp_path / "invalid"),
                            carrier_hz=110, carrier_wav=str(carrier))
    short = tmp_path / "short.wav"
    run("ffmpeg", ["-v", "error", "-i", str(carrier), "-t", "0.5", str(short)])
    with pytest.raises(ValueError, match="sample-aligned"):
        preview_sound_chain(str(source), str(impulse), str(tmp_path / "invalid"),
                            seconds=0.5, carrier_wav=str(short))
    assert not (tmp_path / "invalid").exists()
