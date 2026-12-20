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
